"""Service workspace and customer-visible conversation, with separate session boundaries."""
import hmac
import json
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Response
from pydantic import Field, SecretStr
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import Actor, DUMMY_SALT, SERVER_SECURE_COOKIE, SESSION_DURATION, hash_password, password_digest, token_digest
from .db import Db, utc_iso, utcnow
from .models import (
    AuditEvent, Customer, CustomerCredential, CustomerLoginSession, Message,
    OperationExecution, OperationProposal, Order, ReplyDraft, Staff, Subscription, Ticket, Workspace,
)
from .operations import invalidate_pending, make_decision, operation_view, proposal_execution, stage_operation, submit_draft
from .read_models import customer_view, order_view, subscription_view
from .schemas import Input, TicketInput
from .tickets import get_ticket, record_audit


router = APIRouter()
PORTAL_COOKIE = "servicepilot_customer"
PORTAL_PATH = "/api/portal"
PUBLIC_KINDS = ("customer", "reply", "notice")
TERMINAL = {"confirmed", "archived"}
Lifecycle = Literal["open", "waiting_customer", "waiting_staff", "reply_sent", "confirmed", "archived"]
Priority = Literal["low", "normal", "high"]
ListStatus = Literal["open", "waiting_customer", "waiting_staff", "reply_sent", "confirmed", "archived", "pending_approval"]
RequestKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=120, min_length=1)]


class PortalLogin(Input):
    workspace_slug: str = Field(min_length=2, max_length=50)
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr


class PortalRegister(PortalLogin):
    name: str = Field(min_length=1, max_length=100)
    company: str = Field("", max_length=100)


class PortalIntake(Input):
    title: str = Field(min_length=2, max_length=160)
    body: str = Field(min_length=2, max_length=6000)


class PublicMessage(Input):
    body: str = Field(min_length=2, max_length=6000)


class StaffMessage(PublicMessage):
    kind: Literal["reply", "note"]
    draft_id: int | None = Field(None, gt=0)
    wait_for_customer: bool = False


class TicketPatch(Input):
    status: Lifecycle | None = None
    priority: Priority | None = None
    assignee_id: int | None = Field(None, gt=0)
    labels: list[Annotated[str, Field(min_length=1, max_length=36)]] | None = Field(None, max_length=12)
    mode: Literal["agent", "manual"] | None = None


class OperationInput(Input):
    operation: str = Field(min_length=1, max_length=40)
    parameters: dict = Field(default_factory=dict)
    reason: str = Field(min_length=2, max_length=400)
    draft_id: int | None = Field(None, gt=0)


class SubmitDraft(Input):
    reason: str = Field(min_length=2, max_length=400)
    parameters: dict | None = None


class Decision(Input):
    decision: Literal["approve", "reject", "withdraw"]
    reason: str = Field(min_length=2, max_length=400)


def _password(value: SecretStr, *, registration=False):
    raw = value.get_secret_value()
    minimum = 10 if registration else 1
    if not minimum <= len(raw) <= 120:
        raise HTTPException(422, "密码长度不符合要求")
    return raw


def _portal_identity(db: Session, customer: Customer):
    workspace = db.get(Workspace, customer.workspace_id)
    return {"id": customer.id, "name": customer.name, "email": customer.email,
            "workspace": workspace.name, "workspace_slug": workspace.slug}


def _portal_login(db: Session, customer: Customer, response: Response):
    now = utcnow()
    token = secrets.token_urlsafe(32)
    db.execute(delete(CustomerLoginSession).where(
        CustomerLoginSession.customer_id == customer.id, CustomerLoginSession.expires_at <= now,
    ))
    db.add(CustomerLoginSession(token_hash=token_digest(token), customer_id=customer.id,
                                expires_at=now + SESSION_DURATION))
    identity = _portal_identity(db, customer)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(PORTAL_COOKIE, token, path=PORTAL_PATH, samesite="strict", httponly=True,
                        secure=SERVER_SECURE_COOKIE, max_age=int(SESSION_DURATION.total_seconds()))
    return identity


PortalToken = Annotated[str | None, Cookie(alias=PORTAL_COOKIE)]


def current_customer(db: Db, portal_token: PortalToken = None) -> Customer:
    customer = None
    if portal_token:
        customer = db.scalar(
            select(Customer).join(CustomerLoginSession, CustomerLoginSession.customer_id == Customer.id)
            .where(CustomerLoginSession.token_hash == token_digest(portal_token),
                   CustomerLoginSession.expires_at > utcnow(), Customer.status == "active"),
        )
    if customer is None:
        raise HTTPException(401, "请登录客户门户")
    return customer


PortalCustomer = Annotated[Customer, Depends(current_customer)]


@router.post("/api/portal/register", status_code=201, tags=["客户门户"])
def portal_register(data: PortalRegister, db: Db, response: Response):
    workspace = db.scalar(select(Workspace).where(Workspace.slug == data.workspace_slug))
    if workspace is None:
        raise HTTPException(404, "工作空间不存在")
    email = data.email.casefold()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(422, "请输入有效的邮箱地址")
    salt_hash = hash_password(_password(data.password, registration=True))
    customer = Customer(workspace_id=workspace.id, email=email, name=data.name, company=data.company,
                        plan="未设置", status="active")
    try:
        db.add(customer)
        db.flush()
        db.add(CustomerCredential(customer_id=customer.id, password_hash=salt_hash))
        return _portal_login(db, customer, response)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "该邮箱已登记，请登录或联系工作空间管理员") from None


@router.post("/api/portal/login", tags=["客户门户"])
def portal_login(data: PortalLogin, db: Db, response: Response):
    row = db.execute(
        select(Customer, CustomerCredential).join(Workspace, Workspace.id == Customer.workspace_id)
        .join(CustomerCredential, CustomerCredential.customer_id == Customer.id)
        .where(Workspace.slug == data.workspace_slug, Customer.email == data.email.casefold(),
               Customer.status == "active"),
    ).one_or_none()
    salt, expected = map(bytes.fromhex, row[1].password_hash.split(":")) if row else (DUMMY_SALT, bytes(32))
    if not hmac.compare_digest(password_digest(_password(data.password), salt), expected) or row is None:
        raise HTTPException(401, "工作空间、邮箱或密码有误")
    return _portal_login(db, row[0], response)


@router.get("/api/portal/me", tags=["客户门户"])
def portal_me(db: Db, customer: PortalCustomer, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return _portal_identity(db, customer)


@router.post("/api/portal/logout", status_code=204, tags=["客户门户"])
def portal_logout(db: Db, portal_token: PortalToken = None):
    if portal_token:
        db.execute(delete(CustomerLoginSession).where(CustomerLoginSession.token_hash == token_digest(portal_token)))
        db.commit()
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(PORTAL_COOKIE, path=PORTAL_PATH, httponly=True, secure=SERVER_SECURE_COOKIE,
                           samesite="strict")
    return response


def _customer_ticket(db: Session, customer: Customer, ticket_id: int, *, lock=False):
    query = select(Ticket).where(Ticket.id == ticket_id, Ticket.workspace_id == customer.workspace_id,
                                 Ticket.customer_id == customer.id)
    ticket = db.scalar(query.with_for_update() if lock else query)
    if ticket is None:
        raise HTTPException(404, "未找到工单")
    return ticket


def message_view(row: Message):
    return {"id": row.id, "role": row.role, "kind": row.kind, "body": row.body,
            "author_id": row.author_id, "created_at": utc_iso(row.created_at), "run_id": row.run_id}


def _summary(ticket: Ticket):
    return {"id": ticket.id, "code": f"SP-{ticket.number}", "title": ticket.title, "status": ticket.lifecycle,
            "priority": ticket.priority, "created_at": utc_iso(ticket.created_at), "updated_at": utc_iso(ticket.updated_at)}


def _public_detail(db: Session, ticket: Ticket):
    messages = db.scalars(select(Message).where(
        Message.ticket_id == ticket.id, Message.kind.in_(PUBLIC_KINDS),
    ).order_by(Message.id)).all()
    projection = [_public_message(row) for row in messages]
    return {**_summary(ticket), "messages": projection}


def _public_message(row: Message):
    return {"id": row.id, "role": row.role, "kind": row.kind, "body": row.body, "created_at": utc_iso(row.created_at)}


def _create_ticket(db: Session, customer: Customer, title: str, body: str, priority: str, actor: Staff | None):
    workspace = db.scalar(select(Workspace).where(Workspace.id == customer.workspace_id).with_for_update())
    ticket = Ticket(workspace_id=workspace.id, customer_id=customer.id, number=workspace.next_ticket_number,
                    title=title, priority=priority, assignee_id=actor.id if actor else None)
    workspace.next_ticket_number += 1
    db.add(ticket)
    db.flush()
    db.add(Message(ticket_id=ticket.id, role="customer", kind="customer", body=body))
    record_audit(db, ticket, actor, "ticket.created", {"customer_id": customer.id, "channel": "staff" if actor else "portal"})
    return ticket


@router.get("/api/portal/tickets", tags=["客户门户"])
def portal_tickets(db: Db, customer: PortalCustomer, page: int = Query(1, ge=1, le=100_000),
                   page_size: int = Query(20, ge=1, le=100)):
    query = select(Ticket).where(Ticket.workspace_id == customer.workspace_id, Ticket.customer_id == customer.id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    tickets = db.scalars(query.order_by(Ticket.updated_at.desc(), Ticket.id.desc())
                         .offset((page - 1) * page_size).limit(page_size))
    return {"items": [_summary(ticket) for ticket in tickets], "total": total, "page": page, "page_size": page_size}


@router.post("/api/portal/tickets", status_code=201, tags=["客户门户"])
def portal_create_ticket(data: PortalIntake, db: Db, customer: PortalCustomer):
    ticket = _create_ticket(db, customer, data.title, data.body, "normal", None)
    detail = _public_detail(db, ticket)
    db.commit()
    return detail


@router.get("/api/portal/tickets/{ticket_id}", tags=["客户门户"])
def portal_ticket(ticket_id: int, db: Db, customer: PortalCustomer):
    return _public_detail(db, _customer_ticket(db, customer, ticket_id))


def _pending(ticket_id):
    return select(OperationProposal.id).where(
        OperationProposal.ticket_id == ticket_id, OperationProposal.status == "pending",
    ).exists()


@router.post("/api/portal/tickets/{ticket_id}/messages", status_code=201, tags=["客户门户"])
def portal_reply(ticket_id: int, data: PublicMessage, db: Db, customer: PortalCustomer):
    ticket = _customer_ticket(db, customer, ticket_id, lock=True)
    ticket.conversation_version += 1
    ticket.lifecycle = "open" if ticket.handling_mode == "agent" else "waiting_staff"
    ticket.updated_at = utcnow()
    db.add(Message(ticket_id=ticket.id, role="customer", kind="customer", body=data.body))
    invalidate_pending(db, ticket, "客户提交了新消息，请重新确认原操作请求")
    _supersede_drafts(db, ticket.id)
    record_audit(db, ticket, None, "customer.replied", {"customer_id": customer.id, "revision": ticket.conversation_version})
    detail = _public_detail(db, ticket)
    db.commit()
    return detail


@router.post("/api/portal/tickets/{ticket_id}/confirm", tags=["客户门户"])
def portal_confirm(ticket_id: int, db: Db, customer: PortalCustomer):
    ticket = _customer_ticket(db, customer, ticket_id, lock=True)
    if ticket.lifecycle not in {"confirmed", "archived"}:
        if ticket.lifecycle != "reply_sent" or db.scalar(select(_pending(ticket.id))):
            raise HTTPException(409, "工单尚未发送处理回复，或仍有待批准的操作")
        ticket.lifecycle = "confirmed"
        ticket.conversation_version += 1
        invalidate_pending(db, ticket, "客户确认解决，未下发的提案已失效")
        _supersede_drafts(db, ticket.id)
        ticket.updated_at = utcnow()
        record_audit(db, ticket, None, "customer.confirmed", {"customer_id": customer.id})
    detail = _public_detail(db, ticket)
    db.commit()
    return detail


def _staff_summary(ticket: Ticket, customer: Customer, pending=False):
    return {
        **_summary(ticket), "customer": customer_view(customer), "assignee_id": ticket.assignee_id,
        "labels": ticket.labels or [], "mode": ticket.handling_mode,
        "conversation_version": ticket.conversation_version, "pending_approval": bool(pending),
    }


def _draft_view(draft: ReplyDraft):
    return {"id": draft.id, "runtime_run_id": draft.runtime_run_id, "kind": draft.kind, "state": draft.state,
            "body": draft.body, "evidence": draft.evidence, "created_at": utc_iso(draft.created_at)}


def staff_detail(db: Session, ticket: Ticket):
    customer = db.get(Customer, ticket.customer_id)
    messages = db.scalars(select(Message).where(Message.ticket_id == ticket.id).order_by(Message.id)).all()
    drafts = db.scalars(select(ReplyDraft).where(ReplyDraft.ticket_id == ticket.id).order_by(ReplyDraft.id.desc())).all()
    approvals = db.execute(select(OperationProposal, OperationExecution)
                           .outerjoin(OperationExecution, OperationExecution.proposal_id == OperationProposal.id)
                           .where(OperationProposal.ticket_id == ticket.id).order_by(OperationProposal.id.desc())).all()
    subscription = db.scalar(select(Subscription).where(Subscription.customer_id == ticket.customer_id))
    orders = db.scalars(select(Order).where(Order.customer_id == ticket.customer_id)
                        .order_by(Order.created_at.desc(), Order.id.desc())).all()
    events = db.execute(select(AuditEvent, Staff.name).outerjoin(Staff, Staff.id == AuditEvent.actor_id)
                        .where(AuditEvent.ticket_id == ticket.id).order_by(AuditEvent.id)).all()
    pending = any(proposal.status == "pending" for proposal, _ in approvals)
    return {
        **_staff_summary(ticket, customer, pending),
        "messages": [message_view(message) for message in messages],
        "drafts": [_draft_view(draft) for draft in drafts],
        "approvals": [operation_view(proposal, execution, ticket) for proposal, execution in approvals],
        "subscription": subscription_view(subscription) if subscription else None,
        "orders": [order_view(order) for order in orders],
        "audit": [{"id": event.id, "event": event.event, "details": event.details, "created_at": utc_iso(event.created_at),
                   "actor": name or ("客户" if event.event.startswith("customer.") else "ServicePilot")}
                  for event, name in events],
    }


@router.get("/api/v2/members", tags=["客服工作台"])
def list_members(db: Db, actor: Actor):
    members = db.scalars(select(Staff).where(Staff.workspace_id == actor.workspace_id).order_by(Staff.name, Staff.id))
    return [{"id": row.id, "name": row.name, "role": row.role} for row in members]


@router.get("/api/v2/tickets", tags=["客服工作台"])
def list_tickets(db: Db, actor: Actor, q: str = Query("", max_length=160), status: ListStatus | None = None,
                 priority: Priority | None = None, assignee_id: int | None = Query(None, gt=0),
                 label: str | None = Query(None, max_length=36), page: int = Query(1, ge=1, le=100_000),
                 page_size: int = Query(20, ge=1, le=100)):
    pending = _pending(Ticket.id)
    query = select(Ticket, Customer, pending.label("pending")).join(Customer, Customer.id == Ticket.customer_id)
    query = query.where(Ticket.workspace_id == actor.workspace_id)
    if status == "pending_approval":
        query = query.where(pending)
    elif status:
        query = query.where(Ticket.lifecycle == status)
    if priority:
        query = query.where(Ticket.priority == priority)
    if assignee_id:
        query = query.where(Ticket.assignee_id == assignee_id)
    if label:
        query = query.where(func.json_contains(Ticket.labels, json.dumps(label)))
    if q := q.strip():
        matching = [field.contains(q, autoescape=True) for field in (Ticket.title, Customer.name, Customer.email, Customer.company)]
        number = q.removeprefix("SP-").removeprefix("sp-")
        if number.isascii() and number.isdecimal() and len(number) <= 10:
            matching.append(Ticket.number == int(number))
        query = query.where(or_(*matching))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Ticket.updated_at.desc(), Ticket.id.desc()).offset((page - 1) * page_size)
                      .limit(page_size)).all()
    return {"items": [_staff_summary(ticket, customer, pending) for ticket, customer, pending in rows],
            "total": total, "page": page, "page_size": page_size}


@router.post("/api/v2/tickets", status_code=201, tags=["客服工作台"])
def create_ticket(data: TicketInput, db: Db, actor: Actor):
    customer = db.scalar(select(Customer).where(Customer.id == data.customer_id, Customer.workspace_id == actor.workspace_id))
    if customer is None:
        raise HTTPException(404, "未找到客户")
    ticket = _create_ticket(db, customer, data.title, data.body, data.priority, actor)
    detail = staff_detail(db, ticket)
    db.commit()
    return detail


@router.get("/api/v2/tickets/{ticket_id}", tags=["客服工作台"])
def read_ticket(ticket_id: int, db: Db, actor: Actor):
    return staff_detail(db, get_ticket(db, actor.workspace_id, ticket_id))


def _supersede_drafts(db: Session, ticket_id: int):
    db.execute(update(ReplyDraft).where(ReplyDraft.ticket_id == ticket_id, ReplyDraft.state == "pending")
               .values(state="superseded"))


def _set_lifecycle(db, ticket, status, actor):
    if status == ticket.lifecycle:
        return
    if status == "archived" and ticket.lifecycle == "confirmed":
        ticket.lifecycle = status
        return
    if status in {"open", "waiting_staff"} and not (ticket.lifecycle == "archived" and status == "waiting_staff"):
        ticket.lifecycle = status
        # Changing the target direction after a case was terminal invalidates stale work.
        ticket.conversation_version += 1
        invalidate_pending(db, ticket, "客服更改了处理状态", actor)
        _supersede_drafts(db, ticket.id)
        return
    raise HTTPException(409, "正式回复、客户确认或归档的前置条件尚未满足")


@router.patch("/api/v2/tickets/{ticket_id}", tags=["客服工作台"])
def patch_ticket(ticket_id: int, data: TicketPatch, db: Db, actor: Actor):
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    before = {"status": ticket.lifecycle, "priority": ticket.priority, "assignee_id": ticket.assignee_id,
              "labels": ticket.labels or [], "mode": ticket.handling_mode}
    if "assignee_id" in data.model_fields_set:
        if data.assignee_id is not None and db.scalar(select(Staff.id).where(
            Staff.id == data.assignee_id, Staff.workspace_id == actor.workspace_id,
        )) is None:
            raise HTTPException(404, "未找到当前空间的员工")
        ticket.assignee_id = data.assignee_id
    if data.status is not None:
        _set_lifecycle(db, ticket, data.status, actor)
    if data.priority is not None:
        ticket.priority = data.priority
    if data.labels is not None:
        ticket.labels = list(dict.fromkeys(label.strip() for label in data.labels if label.strip()))
    if data.mode is not None and ticket.handling_mode != data.mode:
        ticket.handling_mode = data.mode
        # Even an in-flight job from before manual takeover/resume cannot publish later.
        ticket.conversation_version += 1
        invalidate_pending(db, ticket, "工单的人工接管方式已改变", actor)
        _supersede_drafts(db, ticket.id)
        if data.mode == "manual" and ticket.lifecycle == "open":
            ticket.lifecycle = "waiting_staff"
    after = {"status": ticket.lifecycle, "priority": ticket.priority, "assignee_id": ticket.assignee_id,
             "labels": ticket.labels or [], "mode": ticket.handling_mode}
    if before != after:
        ticket.updated_at = utcnow()
        record_audit(db, ticket, actor, "ticket.updated", {"before": before, "after": after})
    detail = staff_detail(db, ticket)
    db.commit()
    return detail


def _draft_for_ticket(db, ticket, draft_id):
    draft = db.scalar(select(ReplyDraft).where(ReplyDraft.id == draft_id, ReplyDraft.ticket_id == ticket.id))
    if draft is None:
        raise HTTPException(404, "未找到本工单的草稿")
    if draft.state != "pending" or draft.conversation_version != ticket.conversation_version:
        raise HTTPException(409, "草稿已发送或上下文已改变")
    return draft


@router.post("/api/v2/tickets/{ticket_id}/messages", status_code=201, tags=["客服工作台"])
def send_message(ticket_id: int, data: StaffMessage, db: Db, actor: Actor):
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    draft = None
    if data.draft_id is not None:
        if data.kind != "reply":
            raise HTTPException(422, "内部备注不能提交回复草稿")
        draft = _draft_for_ticket(db, ticket, data.draft_id)
    if data.kind == "reply":
        if ticket.lifecycle in TERMINAL:
            raise HTTPException(409, "请先重新打开工单")
        ticket.lifecycle = "waiting_customer" if data.wait_for_customer or (draft and draft.kind == "clarification") else "reply_sent"
        if draft:
            draft.state = "sent"
            db.flush()
        ticket.conversation_version += 1
        _supersede_drafts(db, ticket.id)
        # A staff reply changes model context, but does not cancel the customer's active request.
        db.execute(update(OperationProposal).where(
            OperationProposal.ticket_id == ticket.id, OperationProposal.status.in_(("draft", "pending")),
        ).values(conversation_version=ticket.conversation_version))
    message = Message(ticket_id=ticket.id, role="operator", kind=data.kind, body=data.body, author_id=actor.id)
    db.add(message)
    db.flush()
    ticket.updated_at = utcnow()
    record_audit(db, ticket, actor, "reply.sent" if data.kind == "reply" else "note.added",
                 {"message_id": message.id, "draft_id": draft.id if draft else None})
    detail = staff_detail(db, ticket)
    db.commit()
    return detail


@router.post("/api/v2/tickets/{ticket_id}/operations", status_code=201, tags=["业务操作"])
def propose(ticket_id: int, data: OperationInput, db: Db, actor: Actor, idempotency_key: RequestKey = None):
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    if idempotency_key is not None and not idempotency_key.strip():
        raise HTTPException(422, "幂等键不能只包含空白字符")
    draft = _draft_for_ticket(db, ticket, data.draft_id) if data.draft_id is not None else None
    proposal = stage_operation(db, ticket, actor, data.operation, data.parameters, data.reason,
                               f"staff:{idempotency_key or secrets.token_hex(32)}", evidence=draft.evidence if draft else None)
    result = operation_view(proposal, proposal_execution(db, proposal.id), ticket)
    db.commit()
    return result


@router.get("/api/v2/approvals", tags=["业务操作"])
def list_approvals(db: Db, actor: Actor,
                   status: Literal["draft", "pending", "approved", "rejected", "withdrawn", "stale"] | None = None,
                   page: int = Query(1, ge=1, le=100_000), page_size: int = Query(20, ge=1, le=100)):
    query = select(OperationProposal, OperationExecution, Ticket).join(Ticket, Ticket.id == OperationProposal.ticket_id)
    query = query.outerjoin(OperationExecution, OperationExecution.proposal_id == OperationProposal.id)
    query = query.where(Ticket.workspace_id == actor.workspace_id)
    if status:
        query = query.where(OperationProposal.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(OperationProposal.created_at.desc(), OperationProposal.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [operation_view(proposal, execution, ticket) for proposal, execution, ticket in rows],
            "total": total, "page": page, "page_size": page_size}


@router.post("/api/v2/approvals/{approval_id}/submit", tags=["业务操作"])
def submit_approval(approval_id: int, data: SubmitDraft, db: Db, actor: Actor):
    result = submit_draft(db, actor, approval_id, data.reason, data.parameters)
    db.commit()
    return result


@router.post("/api/v2/approvals/{approval_id}/decision", tags=["业务操作"])
def decide(approval_id: int, data: Decision, db: Db, actor: Actor):
    result = make_decision(db, actor, approval_id, data.decision, data.reason)
    db.commit()
    return result


def runtime_context(db: Session, workspace_id: int, ticket_id: int):
    ticket = get_ticket(db, workspace_id, ticket_id)
    rows = db.scalars(select(Message).where(Message.ticket_id == ticket.id, Message.kind.in_(PUBLIC_KINDS))
                      .order_by(Message.id.desc()).limit(24)).all()
    return {"ticket_id": ticket.id, "workspace_id": ticket.workspace_id, "customer_id": ticket.customer_id,
            "revision": ticket.conversation_version, "mode": ticket.handling_mode, "lifecycle": ticket.lifecycle,
            "messages": [{"role": "user" if row.kind == "customer" else "assistant", "content": row.body}
                         for row in reversed(rows)]}


def runtime_publish(
    db: Session, actor: Staff, ticket_id: int, revision: int, *, body: str, kind: str,
    proposal: dict | None = None, evidence: list[dict] | None = None, runtime_run_id: int | None = None,
):
    """Persist only reviewable work after rechecking the customer's conversation revision."""
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    if ticket.conversation_version != revision or ticket.handling_mode != "agent" or ticket.lifecycle in TERMINAL:
        raise HTTPException(409, "工单在运行期间已变更，草稿没有提交")
    if runtime_run_id is not None:
        existing = db.scalar(select(ReplyDraft).where(ReplyDraft.runtime_run_id == runtime_run_id))
        if existing:
            staged = db.scalar(select(OperationProposal).where(OperationProposal.runtime_run_id == runtime_run_id))
            return {"draft_id": existing.id, "proposal_id": staged.id if staged else None, "proposal_error": None}
    if kind not in {"reply", "clarification", "handoff"} or not body.strip() or len(body) > 10000:
        raise HTTPException(422, "运行结果无法生成回复草稿")

    proposed = None
    operation_error = None
    if proposal:
        try:
            candidate = OperationInput.model_validate(proposal)
            proposed = stage_operation(
                db, ticket, actor, candidate.operation, candidate.parameters, candidate.reason,
                f"runtime:{runtime_run_id or secrets.token_hex(32)}", evidence=evidence, runtime_run_id=runtime_run_id,
            )
        except HTTPException as error:
            if error.status_code not in {404, 409, 422}:
                raise
            operation_error = error.detail
        except ValueError:
            operation_error = "Agent 返回了无效的操作提案"
    if operation_error:
        kind = "handoff"
    if kind in {"handoff", "clarification"}:
        ticket.lifecycle = "waiting_staff"
    draft = ReplyDraft(ticket_id=ticket.id, runtime_run_id=runtime_run_id, conversation_version=revision,
                       kind=kind, body=body.strip(), evidence=evidence or [])
    db.add(draft)
    db.flush()
    ticket.updated_at = utcnow()
    record_audit(db, ticket, actor, "draft.created", {"draft_id": draft.id, "kind": kind, "proposal_error": operation_error})
    return {"draft_id": draft.id, "proposal_id": proposed.id if proposed else None, "proposal_error": operation_error}
