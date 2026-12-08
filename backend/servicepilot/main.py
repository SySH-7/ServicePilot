"""FastAPI entry point. Mutations return only after their database transaction commits."""

import json
import logging
import os
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from .auth import Actor, SessionToken, authenticate, revoke_session, staff_view
from .db import Db, engine
from .models import Customer, Document
from .read_models import customer_view, document_view, ticket_detail
from .schemas import ActorView, CustomerView, DecisionInput, DocumentView, LoginInput, RunInput, TicketInput, TicketSummary, TicketView, TransitionInput
from .tickets import create_ticket, decide_approval, execute_run, get_ticket, list_tickets, transition_ticket


logger = logging.getLogger(__name__)
app = FastAPI(title="ServicePilot API", version="0.1.0", description="支持工作台 · 工单、工具执行和审批")


@app.exception_handler(OperationalError)
async def database_unavailable(_request, error):
    logger.error("Database operation could not complete (%s)", type(error.orig).__name__)
    return JSONResponse({"detail": "数据库暂时不可用，本次操作未完成。可以稍后重试。"}, status_code=503)


@app.get("/api/health", tags=["运维"])
def health(db: Db):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": engine.dialect.name}


@app.post("/api/login", response_model=ActorView, tags=["会话"])
def login(data: LoginInput, response: Response, db: Db):
    return authenticate(db, data.email, data.password, response)


@app.get("/api/me", response_model=ActorView, tags=["会话"])
def me(actor: Actor, response: Response, db: Db):
    response.headers["Cache-Control"] = "no-store"
    return staff_view(db, actor)


@app.post("/api/logout", status_code=204, tags=["会话"])
def logout(db: Db, session_token: SessionToken = None):
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    revoke_session(db, response, session_token)
    return response


@app.get("/api/customers", response_model=list[CustomerView], tags=["业务上下文"])
def customers(actor: Actor, db: Db):
    rows = db.scalars(select(Customer).where(Customer.workspace_id == actor.workspace_id).order_by(Customer.id))
    return [customer_view(row) for row in rows]


@app.get("/api/kb", response_model=list[DocumentView], tags=["业务上下文"])
def knowledge_base(actor: Actor, db: Db):
    rows = db.scalars(select(Document).where(Document.workspace_id == actor.workspace_id).order_by(Document.id))
    return [document_view(row) for row in rows]


@app.get("/api/tickets", response_model=list[TicketSummary], tags=["工单"])
def tickets(actor: Actor, db: Db):
    return list_tickets(db, actor.workspace_id)


@app.post("/api/tickets", response_model=TicketView, status_code=201, tags=["工单"])
def intake(data: TicketInput, actor: Actor, db: Db):
    return create_ticket(db, actor, data)


@app.get("/api/tickets/{ticket_id}", response_model=TicketView, tags=["工单"])
def ticket(ticket_id: int, actor: Actor, db: Db):
    return ticket_detail(db, get_ticket(db, actor.workspace_id, ticket_id))


@app.post("/api/tickets/{ticket_id}/transition", response_model=TicketView, tags=["工单"])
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


@app.post(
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


@app.post("/api/approvals/{approval_id}/decision", response_model=TicketView, tags=["审批"])
def decide(approval_id: int, data: DecisionInput, actor: Actor, db: Db):
    return decide_approval(db, actor, approval_id, data)


if frontend_dir := os.getenv("PILOT_FRONTEND_DIR"):
    app.mount("/", StaticFiles(directory=Path(frontend_dir), html=True), name="frontend")
