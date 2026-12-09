"""Staff APIs for background execution, event replay and model administration."""

from __future__ import annotations

import asyncio
import json
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from .auth import Actor
from .db import Db
from .models import Staff
from .model_gateway import ModelInput, can_manage_models, config_view, get_config, save_config, set_active, test_config
from .runtime import cancel_run, enqueue_run, event_batch, get_run, list_runs, retry_run
from .runtime_models import ModelConfig


router = APIRouter(prefix="/api/v2", tags=["Agent V2"])
RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "timed_out"]


class StartInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    instruction: str = Field(default="", max_length=1200)


def _mutation_origin(request: Request):
    origin = request.headers.get("Origin")
    if origin is not None and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "此操作仅允许从同源工作台提交")


def _key(value: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
    if not value.strip():
        raise HTTPException(422, "幂等键不能为空白")
    return value


RequestKey = Annotated[str, Depends(_key)]
SameOrigin = Annotated[None, Depends(_mutation_origin)]


@router.post("/tickets/{ticket_id}/runs", status_code=202)
def start(ticket_id: int, body: StartInput, actor: Actor, db: Db, key: RequestKey, _origin: SameOrigin):
    return enqueue_run(db, actor, ticket_id, body.instruction, key)


@router.get("/runs")
def runs(
    actor: Actor, db: Db, page: int = Query(1, ge=1, le=5000), page_size: int = Query(20, ge=1, le=100),
    ticket_id: int | None = Query(None, gt=0), status: RunStatus | None = None,
):
    return list_runs(db, actor, page, page_size, ticket_id, status)


@router.get("/runs/{run_id}")
def run(run_id: int, actor: Actor, db: Db):
    return get_run(db, actor, run_id)


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: int, actor: Actor, db: Db, _origin: SameOrigin):
    return cancel_run(db, actor, run_id)


@router.post("/runs/{run_id}/retry", status_code=202)
def retry(run_id: int, actor: Actor, db: Db, key: RequestKey, _origin: SameOrigin):
    return retry_run(db, actor, run_id, key)


@router.get("/runs/{run_id}/timeline")
def timeline(
    run_id: int, actor: Actor, db: Db, after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=200),
):
    get_run(db, actor, run_id)
    items, finished = event_batch(actor.workspace_id, run_id, after, size=limit)
    return {"items": items, "finished": finished, "cursor": items[-1]["id"] if items else after}


def _sse(item: dict) -> str:
    return (
        f"id: {item['id']}\nevent: {item['event']}\n"
        f"data: {json.dumps(item['data'], ensure_ascii=False, separators=(',', ':'))}\n\n"
    )


@router.get("/runs/{run_id}/events", response_class=StreamingResponse)
def run_events(
    run_id: int, actor: Actor, db: Db, request: Request, after: int = Query(0, ge=0),
    last_event_id: Annotated[int | None, Header(alias="Last-Event-ID", ge=0)] = None,
):
    get_run(db, actor, run_id)
    workspace_id = actor.workspace_id
    db.commit()
    initial = max(after, last_event_id or 0)

    async def replay_and_follow():
        cursor = initial
        keepalive_at = 0.0
        # Send a live connection marker before waiting for additional committed execution events.
        yield ": connected\n\n"
        while not await request.is_disconnected():
            items, finished = await run_in_threadpool(event_batch, workspace_id, run_id, cursor)
            for item in items:
                cursor = item["id"]
                yield _sse(item)
            if finished:
                break
            if not items:
                now = monotonic()
                if now >= keepalive_at:
                    yield ": keepalive\n\n"
                    keepalive_at = now + 12
                await asyncio.sleep(0.18)

    return StreamingResponse(
        replay_and_follow(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-store, no-transform", "X-Accel-Buffering": "no"},
    )


def require_manager(actor: Actor):
    if not can_manage_models(actor):
        raise HTTPException(403, "缺少模型配置管理权限")
    return actor


ModelManager = Annotated[Staff, Depends(require_manager)]


async def _model_input(request: Request) -> ModelInput:
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 16000:
            raise HTTPException(413, "模型配置超出大小限制")
    try:
        return ModelInput.model_validate_json(content)
    except ValidationError as exc:
        # FastAPI's default validation detail echoes invalid input. Never include credential-bearing fields.
        names = {
            str(error["loc"][0]) for error in exc.errors(include_input=False, include_context=False)
            if error["loc"] and error["loc"][0] in ModelInput.model_fields
        }
        fields = ", ".join(sorted(names))
        message = f"模型配置参数无效：{fields}" if fields else "模型配置参数无效"
        raise HTTPException(422, message) from None


ModelPayload = Annotated[ModelInput, Depends(_model_input)]


@router.get("/models")
def model_configs(actor: Actor, db: Db):
    allowed = can_manage_models(actor)
    items = []
    if allowed:
        configs = db.scalars(select(ModelConfig).where(ModelConfig.workspace_id == actor.workspace_id)
                             .order_by(ModelConfig.id.desc())).all()
        items = [config_view(config) for config in configs]
    return {"can_manage": allowed, "items": items}


@router.get("/models/{config_id}")
def model_config(config_id: int, actor: ModelManager, db: Db):
    return config_view(get_config(db, actor.workspace_id, config_id))


@router.post("/models", status_code=201)
def create_model(actor: ModelManager, db: Db, _origin: SameOrigin, body: ModelPayload):
    return save_config(db, actor.workspace_id, body)


@router.put("/models/{config_id}")
def update_model(config_id: int, actor: ModelManager, db: Db, _origin: SameOrigin, body: ModelPayload):
    return save_config(db, actor.workspace_id, body, config_id)


@router.post("/models/{config_id}/test")
def probe_model(config_id: int, actor: ModelManager, db: Db, _origin: SameOrigin):
    return test_config(db, actor.workspace_id, config_id)


@router.post("/models/{config_id}/activate")
def activate_model(config_id: int, actor: ModelManager, db: Db, _origin: SameOrigin):
    return set_active(db, actor.workspace_id, config_id, True)


@router.post("/models/{config_id}/deactivate")
def deactivate_model(config_id: int, actor: ModelManager, db: Db, _origin: SameOrigin):
    return set_active(db, actor.workspace_id, config_id, False)
