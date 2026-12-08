"""Compose the public projections used by the queue and case workspace."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import utc_iso
from .models import Approval, AuditEvent, Customer, Document, Evidence, Message, Order, Run, Staff, Subscription, Ticket, ToolStep


def customer_view(row: Customer) -> dict:
    return {field: getattr(row, field) for field in ("id", "name", "email", "company", "plan", "status")}


def document_view(row: Document) -> dict:
    return {field: getattr(row, field) for field in ("id", "title", "section", "excerpt")}


def subscription_view(row: Subscription) -> dict:
    return {
        "id": row.id, "plan": row.plan, "status": row.status,
        "auto_renew": row.auto_renew, "renews_at": utc_iso(row.renews_at),
    }


def order_view(row: Order) -> dict:
    return {
        "id": row.id, "code": row.code, "amount_cents": row.amount_cents,
        "currency": row.currency, "status": row.status, "created_at": utc_iso(row.created_at),
    }


def step_view(row: ToolStep) -> dict:
    return {
        "id": row.id, "position": row.position, "tool": row.tool, "label": row.label, "status": row.status,
        "input": row.input, "output": row.output, "error": row.error, "duration_ms": row.duration_ms,
        "created_at": utc_iso(row.created_at),
    }


def evidence_view(row: Evidence) -> dict:
    return {field: getattr(row, field) for field in ("document_id", "title", "section", "excerpt")}


def run_view(row: Run, steps: list[ToolStep], evidence: list[Evidence]) -> dict:
    return {
        "id": row.id, "status": row.status, "mode": row.mode, "question": row.question, "answer": row.answer,
        "created_at": utc_iso(row.created_at), "finished_at": utc_iso(row.finished_at),
        "steps": [step_view(step) for step in steps],
        "evidence": [evidence_view(item) for item in evidence],
    }


def approval_view(row: Approval) -> dict:
    return {
        "id": row.id, "run_id": row.run_id, "status": row.status, "action": row.action,
        "title": row.title, "reason": row.reason, "decision_reason": row.decision_reason,
        "created_at": utc_iso(row.created_at), "decided_at": utc_iso(row.decided_at),
        "before": row.before, "after": row.after,
    }


def ticket_summary(row: Ticket, customer: Customer) -> dict:
    return {
        "id": row.id, "code": f"SP-{row.number}", "title": row.title, "status": row.status,
        "priority": row.priority, "created_at": utc_iso(row.created_at), "updated_at": utc_iso(row.updated_at),
        "customer": customer_view(customer),
    }


def latest_order(db: Session, customer_id: int) -> Order | None:
    return db.scalar(
        select(Order).where(Order.customer_id == customer_id).order_by(Order.created_at.desc(), Order.id.desc()).limit(1)
    )


def ticket_detail(db: Session, row: Ticket) -> dict:
    customer = db.get(Customer, row.customer_id)
    subscription = db.scalar(select(Subscription).where(Subscription.customer_id == row.customer_id))
    order = latest_order(db, row.customer_id)
    messages = db.scalars(select(Message).where(Message.ticket_id == row.id).order_by(Message.id)).all()
    runs = db.scalars(select(Run).where(Run.ticket_id == row.id).order_by(Run.id)).all()
    approvals = db.scalars(select(Approval).where(Approval.ticket_id == row.id).order_by(Approval.id)).all()
    audit = db.execute(
        select(AuditEvent, Staff.name).outerjoin(Staff, Staff.id == AuditEvent.actor_id)
        .where(AuditEvent.ticket_id == row.id).order_by(AuditEvent.id)
    ).all()

    run_ids = [run.id for run in runs]
    steps_by_run = {run_id: [] for run_id in run_ids}
    evidence_by_run = {run_id: [] for run_id in run_ids}
    if run_ids:
        for step in db.scalars(select(ToolStep).where(ToolStep.run_id.in_(run_ids)).order_by(ToolStep.position)):
            steps_by_run[step.run_id].append(step)
        for item in db.scalars(select(Evidence).where(Evidence.run_id.in_(run_ids)).order_by(Evidence.id)):
            evidence_by_run[item.run_id].append(item)

    return {
        **ticket_summary(row, customer),
        "messages": [{"id": m.id, "role": m.role, "body": m.body, "created_at": utc_iso(m.created_at), "run_id": m.run_id} for m in messages],
        "runs": [run_view(run, steps_by_run[run.id], evidence_by_run[run.id]) for run in runs],
        "approvals": [approval_view(item) for item in approvals],
        "subscription": subscription_view(subscription) if subscription is not None else None,
        "order": order_view(order) if order is not None else None,
        "audit": [
            {"id": item.id, "event": item.event, "actor": actor or "ServicePilot Agent",
             "details": item.details, "created_at": utc_iso(item.created_at)}
            for item, actor in audit
        ],
    }
