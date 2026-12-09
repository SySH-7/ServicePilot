"""Transactional workflow for case intake, agent runs and reviewer decisions."""

import hashlib
import secrets

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .agent import execute_agent
from .db import utcnow
from .models import Approval, AuditEvent, Customer, Evidence, Message, Run, Staff, Subscription, Ticket, ToolStep, Workspace
from .read_models import run_view, subscription_view, ticket_detail, ticket_summary
from .schemas import DecisionInput, TicketInput


TRANSITIONS = {
    "open": {"needs_human", "resolved"},
    "needs_human": {"open", "resolved"},
    "resolved": {"open"},
    "pending_approval": set(),
}


def record_audit(db: Session, ticket: Ticket, actor: Staff | None, event: str, details: dict):
    db.add(AuditEvent(ticket_id=ticket.id, actor_id=actor.id if actor else None, event=event, details=details))


def get_ticket(db: Session, workspace_id: int, ticket_id: int, *, lock: bool = False) -> Ticket:
    query = select(Ticket).where(Ticket.id == ticket_id, Ticket.workspace_id == workspace_id)
    if lock:
        query = query.with_for_update()
    ticket = db.scalar(query)
    if ticket is None:
        raise HTTPException(404, "未找到工单")
    return ticket


def list_tickets(db: Session, workspace_id: int) -> list[dict]:
    query = (
        select(Ticket, Customer)
        .join(Customer, Customer.id == Ticket.customer_id)
        .where(Ticket.workspace_id == workspace_id)
        .order_by(Ticket.updated_at.desc(), Ticket.id.desc())
        .limit(200)
    )
    return [ticket_summary(ticket, customer) for ticket, customer in db.execute(query)]


def create_ticket(db: Session, actor: Staff, data: TicketInput) -> dict:
    customer_id = db.scalar(select(Customer.id).where(Customer.id == data.customer_id, Customer.workspace_id == actor.workspace_id))
    if customer_id is None:
        raise HTTPException(404, "未找到客户")

    workspace = db.scalar(select(Workspace).where(Workspace.id == actor.workspace_id).with_for_update())
    ticket = Ticket(
        workspace_id=workspace.id, customer_id=customer_id, number=workspace.next_ticket_number,
        title=data.title, priority=data.priority,
    )
    workspace.next_ticket_number += 1
    db.add(ticket)
    db.flush()
    db.add(Message(ticket_id=ticket.id, role="customer", kind="customer", body=data.body))
    record_audit(db, ticket, actor, "ticket.created", {"status": ticket.status, "priority": ticket.priority})
    result = ticket_detail(db, ticket)
    db.commit()
    return result


def transition_ticket(db: Session, actor: Staff, ticket_id: int, target: str) -> dict:
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    if target != ticket.status:
        if target not in TRANSITIONS[ticket.status]:
            raise HTTPException(409, "此状态变更需要完成审批或先重新打开工单")
        initial = ticket.status
        ticket.status = target
        ticket.updated_at = utcnow()
        record_audit(db, ticket, actor, "ticket.transitioned", {"from": initial, "to": target})
    result = ticket_detail(db, ticket)
    db.commit()
    return result


def _run_projection(db: Session, run: Run) -> dict:
    steps = db.scalars(select(ToolStep).where(ToolStep.run_id == run.id).order_by(ToolStep.position)).all()
    evidence = db.scalars(select(Evidence).where(Evidence.run_id == run.id).order_by(Evidence.id)).all()
    return run_view(run, steps, evidence)


def execute_run(
    db: Session, actor: Staff, ticket_id: int, question: str, request_key: str | None,
    *, include_operator: bool = True, allow_model: bool = True,
) -> dict:
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    key = hashlib.sha256(request_key.encode()).hexdigest() if request_key else secrets.token_hex(32)
    existing_run = db.scalar(select(Run).where(Run.ticket_id == ticket.id, Run.idempotency_key == key))
    if existing_run:
        if existing_run.question != question or existing_run.actor_id != actor.id:
            raise HTTPException(409, "此幂等键已用于其他运行请求")
        result = _run_projection(db, existing_run)
        db.commit()
        return result
    if ticket.status == "resolved":
        raise HTTPException(409, "请先重新打开已解决的工单")

    started = utcnow()
    result = execute_agent(
        db, ticket, question, already_pending=ticket.status == "pending_approval", allow_model=allow_model,
    )
    run = Run(
        ticket_id=ticket.id, actor_id=actor.id, idempotency_key=key, question=question,
        mode=result.mode, status=result.status, answer=result.answer, created_at=started, finished_at=utcnow(),
    )
    db.add(run)
    db.flush()
    db.add_all(ToolStep(run_id=run.id, **step) for step in result.steps)
    db.add_all(
        Evidence(run_id=run.id, document_id=doc.id, title=doc.title, section=doc.section, excerpt=doc.excerpt)
        for doc in result.documents
    )
    if include_operator:
        db.add(Message(ticket_id=ticket.id, run_id=run.id, role="operator", body=question, created_at=started))
    db.add(Message(ticket_id=ticket.id, run_id=run.id, role="assistant", kind="draft", body=result.answer))
    record_audit(db, ticket, actor, f"run.{result.status}", {"run_id": run.id, "mode": result.mode})
    initial = ticket.status
    if result.request_pause and result.subscription is not None:
        subscription = result.subscription
        before = subscription_view(subscription)
        approval = Approval(
            ticket_id=ticket.id, run_id=run.id, subscription_id=subscription.id, expected_version=subscription.version,
            action="pause_renewal", title="暂停自动续费",
            reason="工单包含明确的暂停续费请求，且账户、订阅及政策均已核验。",
            before=before, after={**before, "auto_renew": False},
        )
        db.add(approval)
        db.flush()
        ticket.status = "pending_approval"
        record_audit(db, ticket, None, "approval.requested", {"approval_id": approval.id, "action": approval.action})
    elif result.handoff and ticket.status != "pending_approval":
        ticket.status = "needs_human"

    if ticket.status != initial:
        record_audit(db, ticket, None, "ticket.transitioned", {"from": initial, "to": ticket.status})
    ticket.updated_at = utcnow()
    view = _run_projection(db, run)
    db.commit()
    return view


def decide_approval(db: Session, actor: Staff, approval_id: int, data: DecisionInput) -> dict:
    if actor.role != "reviewer":
        raise HTTPException(403, "仅审核员可批准或拒绝操作")

    ticket_id = db.scalar(
        select(Approval.ticket_id).join(Ticket, Ticket.id == Approval.ticket_id)
        .where(Approval.id == approval_id, Ticket.workspace_id == actor.workspace_id)
    )
    if ticket_id is None:
        raise HTTPException(404, "未找到审批")
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    approval = db.scalar(select(Approval).where(Approval.id == approval_id, Approval.ticket_id == ticket.id).with_for_update())
    if approval.status != "pending":
        if approval.requested_decision != data.decision or approval.decision_reason != data.reason:
            raise HTTPException(409, "这项审批已经处理")
        replay = ticket_detail(db, ticket)
        db.commit()
        return replay

    if data.decision == "approve":
        subscription = db.scalar(
            select(Subscription).where(
                Subscription.id == approval.subscription_id, Subscription.customer_id == ticket.customer_id,
            ).with_for_update()
        )
        customer = db.get(Customer, ticket.customer_id)
        if (
            subscription is not None and subscription.version == approval.expected_version
            and subscription.status == "active" and subscription.auto_renew and customer.status == "active"
        ):
            subscription.auto_renew = False
            subscription.version += 1
            approval.status = "approved"
            ticket.status = "resolved"
        else:
            approval.status = "stale"
            ticket.status = "needs_human"
    else:
        approval.status = "rejected"
        ticket.status = "needs_human"

    approval.requested_decision = data.decision
    approval.decided_by = actor.id
    approval.decided_at = utcnow()
    approval.decision_reason = data.reason
    ticket.updated_at = approval.decided_at
    db.flush()

    record_audit(db, ticket, actor, f"approval.{approval.status}", {
        "approval_id": approval.id,
        "action": approval.action,
        "reason": data.reason,
        "before": approval.before,
        "after": approval.after if approval.status == "approved" else None,
    })
    record_audit(db, ticket, actor, "ticket.transitioned", {"from": "pending_approval", "to": ticket.status})
    result = ticket_detail(db, ticket)
    db.commit()
    return result
