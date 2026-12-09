"""FastAPI entry point. Mutations return only after their database transaction commits."""

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, FastAPI, Header, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from .auth import Actor, SessionToken, authenticate, revoke_session, staff_view
from .db import Db, engine
from .knowledge import router as knowledge_router
from .lifecycle import router as lifecycle_router
from .model_gateway import can_manage_models
from .models import Customer, Document, Staff, Workspace
from .read_models import customer_view, document_view, ticket_detail
from .runtime import start_runtime_worker, stop_runtime_worker
from .runtime_api import router as runtime_router
from .schemas import ActorView, CustomerView, DecisionInput, DocumentView, LoginInput, RunInput, TicketInput, TicketSummary, TicketView, TransitionInput
from .workspace_api import router as workspace_router
from .tickets import create_ticket, decide_approval, execute_run, get_ticket, list_tickets, transition_ticket


logger = logging.getLogger(__name__)
common = APIRouter()
legacy_mutations = APIRouter()


class StaffSession(ActorView):
    workspace_id: int
    workspace_slug: str
    can_manage_models: bool


def session_projection(db: Db, actor: Staff, view: dict):
    workspace = db.get(Workspace, actor.workspace_id)
    return {**view, "workspace_id": workspace.id, "workspace_slug": workspace.slug,
            "can_manage_models": can_manage_models(actor)}


async def database_unavailable(_request, error):
    logger.error("Database operation could not complete (%s)", type(error.orig).__name__)
    return JSONResponse({"detail": "数据库暂时不可用，本次操作未完成。可以稍后重试。"}, status_code=503)


@common.get("/api/health", tags=["运维"])
def health(db: Db):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": engine.dialect.name}


@common.post("/api/login", response_model=StaffSession, tags=["会话"])
def login(data: LoginInput, response: Response, db: Db):
    view = authenticate(db, data.email, data.password, response)
    return session_projection(db, db.get(Staff, view["id"]), view)


@common.get("/api/me", response_model=StaffSession, tags=["会话"])
def me(actor: Actor, response: Response, db: Db):
    response.headers["Cache-Control"] = "no-store"
    return session_projection(db, actor, staff_view(db, actor))


@common.post("/api/logout", status_code=204, tags=["会话"])
def logout(db: Db, session_token: SessionToken = None):
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    revoke_session(db, response, session_token)
    return response


@common.get("/api/customers", response_model=list[CustomerView], tags=["业务上下文"])
def customers(actor: Actor, db: Db):
    rows = db.scalars(select(Customer).where(Customer.workspace_id == actor.workspace_id).order_by(Customer.id))
    return [customer_view(row) for row in rows]


@common.get("/api/kb", response_model=list[DocumentView], tags=["业务上下文"])
def knowledge_base(actor: Actor, db: Db):
    rows = db.scalars(select(Document).where(Document.workspace_id == actor.workspace_id).order_by(Document.id))
    return [document_view(row) for row in rows]


@common.get("/api/tickets", response_model=list[TicketSummary], tags=["工单"])
def tickets(actor: Actor, db: Db):
    return list_tickets(db, actor.workspace_id)


@legacy_mutations.post("/api/tickets", response_model=TicketView, status_code=201, tags=["工单"])
def intake(data: TicketInput, actor: Actor, db: Db):
    return create_ticket(db, actor, data)


@common.get("/api/tickets/{ticket_id}", response_model=TicketView, tags=["工单"])
def ticket(ticket_id: int, actor: Actor, db: Db):
    return ticket_detail(db, get_ticket(db, actor.workspace_id, ticket_id))


@legacy_mutations.post("/api/tickets/{ticket_id}/transition", response_model=TicketView, tags=["工单"])
def transition(ticket_id: int, data: TransitionInput, actor: Actor, db: Db):
    return transition_ticket(db, actor, ticket_id, data.status)


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _run_events(ticket_id: int, run: dict):
    yield _sse("run_started", {"ticket_id": ticket_id, "run_id": run["id"], "mode": run["mode"]})
    for step in run["steps"]:
        yield _sse("tool", step)
    answer = run["answer"]
    for offset in range(0, len(answer), 24):
        yield _sse("delta", {"text": answer[offset:offset + 24]})
    yield _sse("completed", {"ticket_id": ticket_id, "run_id": run["id"], "status": run["status"]})


@legacy_mutations.post(
    "/api/tickets/{ticket_id}/runs", response_class=StreamingResponse, tags=["Agent"],
    responses={200: {"description": "已提交运行的事件流", "content": {"text/event-stream": {}}}},
)
def analyze(
    ticket_id: int, data: RunInput, actor: Actor, db: Db,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=120)] = None,
):
    if idempotency_key is not None and not idempotency_key.strip():
        raise HTTPException(422, "幂等键不能为空白")
    run = execute_run(db, actor, ticket_id, data.question, idempotency_key)
    return StreamingResponse(
        _run_events(ticket_id, run), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@legacy_mutations.post("/api/approvals/{approval_id}/decision", response_model=TicketView, tags=["审批"])
def decide(approval_id: int, data: DecisionInput, actor: Actor, db: Db):
    return decide_approval(db, actor, approval_id, data)


async def validation_failed(_request, error: RequestValidationError):
    # FastAPI defaults include each raw input, including secrets rejected by validation.
    errors = [
        {"loc": item["loc"], "type": item["type"], "msg": "输入值不符合字段要求"}
        for item in error.errors()
    ]
    return JSONResponse({"detail": errors}, status_code=422)


def make_legacy_test_app() -> FastAPI:
    """Offline historical tests for old contracts. The running product cannot mount these writes."""
    historical = FastAPI(title="ServicePilot historical test fixture")
    historical.add_exception_handler(OperationalError, database_unavailable)
    historical.add_exception_handler(RequestValidationError, validation_failed)
    historical.include_router(common)
    historical.include_router(legacy_mutations)
    return historical


@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_runtime_worker()
    try:
        yield
    finally:
        stop_runtime_worker()


app = FastAPI(title="ServicePilot API", version="0.2.0", description="客户服务、Agent 运行与受控业务操作",
              lifespan=lifespan)
app.add_exception_handler(OperationalError, database_unavailable)
app.add_exception_handler(RequestValidationError, validation_failed)
for router in (common, lifecycle_router, knowledge_router, workspace_router, runtime_router):
    app.include_router(router)
if frontend_dir := os.getenv("PILOT_FRONTEND_DIR"):
    app.mount("/", StaticFiles(directory=Path(frontend_dir), html=True), name="frontend")
