"""Plan and execute registered business operations under independent approval."""
from dataclasses import dataclass
from functools import partial
import hashlib
from typing import Callable

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .db import utc_iso, utcnow
from .models import Customer, Message, OperationExecution, OperationProposal, Order, Refund, ReplyDraft, Staff, Subscription, Ticket
from .tickets import get_ticket, record_audit


class OperationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RefundParams(OperationParams):
    order_id: int = Field(strict=True, gt=0)
    amount_cents: int = Field(strict=True, gt=0, le=2_147_483_647)


@dataclass(frozen=True)
class Change:
    target: Subscription | Order
    before: dict
    after: dict


@dataclass(frozen=True)
class Operation:
    title: str
    risk: str
    schema: type[OperationParams]
    preview: Callable[[Session, Ticket, OperationParams, bool], Change]
    apply: Callable[[Session, Change, OperationExecution], None]
    message: str


def _renewal(db, ticket, _params, lock, *, enabled):
    query = select(Subscription).where(Subscription.customer_id == ticket.customer_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "未找到本工单客户的订阅")
    customer = db.get(Customer, ticket.customer_id)
    if customer.status != "active" or row.status != "active" or row.auto_renew == enabled:
        raise HTTPException(409, "订阅目前无法执行此续费变更")
    before = {"id": row.id, "plan": row.plan, "status": row.status, "auto_renew": row.auto_renew,
              "renews_at": utc_iso(row.renews_at), "version": row.version}
    return Change(row, before, {**before, "auto_renew": enabled, "version": row.version + 1})


def _set_renewal(_db, change, _execution):
    change.target.auto_renew = change.after["auto_renew"]
    change.target.version = change.after["version"]


def _refund(db, ticket, params, lock):
    query = select(Order).where(Order.id == params.order_id, Order.customer_id == ticket.customer_id)
    order = db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise HTTPException(404, "未找到本工单客户的订单")
    if order.status != "paid":
        raise HTTPException(409, "只有已支付且尚有可退金额的订单允许退款")
    refunded = int(db.scalar(select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(Refund.order_id == order.id)))
    remaining = order.amount_cents - refunded
    if params.amount_cents > remaining:
        raise HTTPException(409, "申请金额超过订单可退金额")
    total = refunded + params.amount_cents
    before = {"id": order.id, "code": order.code, "currency": order.currency, "status": order.status,
              "amount_cents": order.amount_cents, "refunded_cents": refunded,
              "refundable_cents": remaining, "version": order.version}
    after = {
        **before, "status": "refunded" if total == order.amount_cents else "paid",
        "refunded_cents": total, "refundable_cents": remaining - params.amount_cents, "version": order.version + 1,
    }
    return Change(order, before, after)


def _record_refund(db, change, execution):
    amount = change.after["refunded_cents"] - change.before["refunded_cents"]
    change.target.version = change.after["version"]
    change.target.status = change.after["status"]
    db.add(Refund(execution_id=execution.id, order_id=change.target.id, amount_cents=amount))


OPERATIONS = {
    "pause_renewal": Operation("暂停自动续费", "medium", OperationParams, partial(_renewal, enabled=False),
                               _set_renewal, "已暂停订阅自动续费。本期订阅权益保持到期。"),
    "resume_renewal": Operation("恢复自动续费", "medium", OperationParams, partial(_renewal, enabled=True),
                                _set_renewal, "已恢复订阅自动续费。"),
    "refund_order": Operation("订单退款", "high", RefundParams, _refund, _record_refund, "合成订单退款已执行。"),
}


def parse_parameters(operation, data):
    spec = OPERATIONS.get(operation)
    if spec is None:
        raise HTTPException(422, "不支持此业务操作")
    try:
        return spec, spec.schema.model_validate(data)
    except ValidationError:
        raise HTTPException(422, "业务操作参数不符合要求") from None


def operation_view(proposal: OperationProposal, execution: OperationExecution | None = None, ticket=None):
    return {
        "id": proposal.id, "ticket_id": proposal.ticket_id,
        "operation": proposal.operation, "action": proposal.operation,
        "title": OPERATIONS[proposal.operation].title, "risk": proposal.risk, "status": proposal.status,
        "reason": proposal.reason, "decision_reason": proposal.decision_reason, "requested_by": proposal.requested_by,
        "decided_by": proposal.decided_by, "runtime_run_id": proposal.runtime_run_id,
        "before": proposal.before, "after": proposal.after, "evidence": proposal.evidence,
        "created_at": utc_iso(proposal.created_at), "decided_at": utc_iso(proposal.decided_at),
        "ticket": {"code": f"SP-{ticket.number}", "title": ticket.title} if ticket else None,
        "execution": {"id": execution.id, "status": execution.status, "result": execution.result,
                      "created_at": utc_iso(execution.created_at)} if execution else None,
    }


def proposal_execution(db: Session, proposal_id: int):
    return db.scalar(select(OperationExecution).where(OperationExecution.proposal_id == proposal_id))


def stage_operation(
    db: Session, ticket: Ticket, actor: Staff, operation: str, parameters: dict, reason: str, key: str,
    *, evidence: list[dict] | None = None, runtime_run_id: int | None = None,
) -> OperationProposal:
    """The caller holds the ticket lock and controls commit."""
    if actor.workspace_id != ticket.workspace_id:
        raise HTTPException(404, "未找到工单")
    request_key = hashlib.sha256(key.encode()).hexdigest()
    spec, parsed = parse_parameters(operation, parameters)
    existing = db.scalar(select(OperationProposal).where(
        OperationProposal.ticket_id == ticket.id, OperationProposal.request_key == request_key,
    ))
    if existing is not None:
        if (
            existing.requested_by != actor.id or existing.operation != operation
            or existing.parameters != parsed.model_dump() or existing.reason != reason
        ):
            raise HTTPException(409, "幂等键已用于另一条业务操作")
        return existing
    if ticket.lifecycle in {"confirmed", "archived"}:
        raise HTTPException(409, "请先重新打开工单")
    if db.scalar(select(OperationProposal.id).where(
        OperationProposal.ticket_id == ticket.id, OperationProposal.status.in_(("draft", "pending")),
    ).limit(1)) is not None:
        raise HTTPException(409, "此工单已有待处理提案，请先处理或撤回")
    change = spec.preview(db, ticket, parsed, False)
    status = "draft" if runtime_run_id is not None else "pending"
    proposal = OperationProposal(
        ticket_id=ticket.id, requested_by=actor.id, request_key=request_key, runtime_run_id=runtime_run_id,
        subscription_id=change.target.id if isinstance(change.target, Subscription) else None,
        order_id=change.target.id if isinstance(change.target, Order) else None,
        expected_version=change.target.version, conversation_version=ticket.conversation_version,
        operation=operation, risk=spec.risk, status=status, reason=reason, parameters=parsed.model_dump(),
        before=change.before, after=change.after, evidence=evidence or [],
    )
    db.add(proposal)
    db.flush()
    audit_event = "operation.proposed" if status == "draft" else "approval.requested"
    record_audit(db, ticket, actor, audit_event,
                 {"proposal_id": proposal.id, "operation": operation, "risk": spec.risk})
    return proposal


def invalidate_pending(db: Session, ticket: Ticket, reason: str, actor: Staff | None = None):
    """Called while the ticket is locked, before the new customer response is published."""
    proposals = db.scalars(select(OperationProposal).where(
        OperationProposal.ticket_id == ticket.id, OperationProposal.status.in_(("draft", "pending")),
    ).with_for_update()).all()
    for proposal in proposals:
        proposal.status = "stale"
        proposal.decision_reason = reason
        proposal.decided_at = utcnow()
        record_audit(db, ticket, actor, "approval.stale", {"proposal_id": proposal.id, "reason": reason})
    return proposals


def _lock_proposal(db: Session, actor: Staff, proposal_id: int):
    # Acquisition order: ticket, proposal, then operation-specific target. Targets also protect refund totals.
    ticket_id = db.scalar(
        select(OperationProposal.ticket_id).join(Ticket, Ticket.id == OperationProposal.ticket_id)
        .where(OperationProposal.id == proposal_id, Ticket.workspace_id == actor.workspace_id),
    )
    if ticket_id is None:
        raise HTTPException(404, "未找到审批")
    ticket = get_ticket(db, actor.workspace_id, ticket_id, lock=True)
    proposal = db.scalar(select(OperationProposal).where(OperationProposal.id == proposal_id).with_for_update())
    return ticket, proposal


def _target_id(proposal: OperationProposal):
    return proposal.subscription_id if proposal.subscription_id is not None else proposal.order_id


def submit_draft(db: Session, actor: Staff, proposal_id: int, reason: str, parameters: dict | None):
    ticket, proposal = _lock_proposal(db, actor, proposal_id)
    if actor.id != proposal.requested_by:
        raise HTTPException(403, "只有发起者可以提交此提案")
    packet = proposal.parameters if parameters is None else parameters
    spec, parsed = parse_parameters(proposal.operation, packet)
    if proposal.status == "pending" and proposal.reason == reason and proposal.parameters == parsed.model_dump():
        return operation_view(proposal, ticket=ticket)
    if proposal.status != "draft":
        raise HTTPException(409, "提案不处于可提交的草稿状态")
    if proposal.order_id is not None and parsed.order_id != proposal.order_id:
        raise HTTPException(409, "如需更换订单，请撤回并重新提交")
    try:
        change = spec.preview(db, ticket, parsed, True)
    except HTTPException as error:
        if error.status_code not in {404, 409}:
            raise
        change = None
    if (
        change is None or change.target.id != _target_id(proposal) or change.target.version != proposal.expected_version
        or ticket.conversation_version != proposal.conversation_version or ticket.lifecycle in {"confirmed", "archived"}
    ):
        proposal.status = "stale"
        proposal.decision_reason = "提案审核前业务对象或会话已改变"
        proposal.decided_at = utcnow()
        record_audit(db, ticket, actor, "approval.stale", {"proposal_id": proposal.id, "reason": proposal.decision_reason})
    else:
        proposal.status = "pending"
        proposal.parameters = parsed.model_dump()
        proposal.reason = reason
        proposal.before = change.before
        proposal.after = change.after
        record_audit(db, ticket, actor, "approval.requested",
                     {"proposal_id": proposal.id, "operation": proposal.operation, "risk": proposal.risk})
    ticket.updated_at = utcnow()
    db.flush()
    return operation_view(proposal, ticket=ticket)


def make_decision(db: Session, actor: Staff, proposal_id: int, decision: str, reason: str):
    ticket, proposal = _lock_proposal(db, actor, proposal_id)
    if decision == "withdraw":
        if actor.id != proposal.requested_by:
            raise HTTPException(403, "只有发起者可以撤回提案")
    elif actor.role != "reviewer" or actor.id == proposal.requested_by:
        raise HTTPException(403, "需要由发起者以外的审批员决定")

    active = {"draft", "pending"} if decision == "withdraw" else {"pending"}
    if proposal.status not in active:
        if proposal.requested_decision == decision and proposal.decided_by == actor.id and proposal.decision_reason == reason:
            return operation_view(proposal, proposal_execution(db, proposal.id), ticket)
        raise HTTPException(409, "提案已结束或已失效")

    execution = None
    if decision == "approve":
        spec, parsed = parse_parameters(proposal.operation, proposal.parameters)
        change = None
        if ticket.conversation_version == proposal.conversation_version:
            try:
                change = spec.preview(db, ticket, parsed, True)
            except HTTPException as error:
                if error.status_code not in {404, 409}:
                    raise
        if change is None or change.target.id != _target_id(proposal) or change.target.version != proposal.expected_version:
            proposal.status = "stale"
        else:
            proposal.status = "approved"
            execution = OperationExecution(proposal_id=proposal.id, status="succeeded", result=change.after)
            db.add(execution)
            db.flush()
            spec.apply(db, change, execution)
            ticket.conversation_version += 1
            db.execute(update(ReplyDraft).where(ReplyDraft.ticket_id == ticket.id, ReplyDraft.state == "pending")
                       .values(state="superseded"))
            notice = spec.message
            if proposal.operation == "refund_order":
                refund_amount = parsed.amount_cents / 100
                notice = f"订单 {change.before['code']} 的合成退款已执行，金额 {refund_amount:.2f} {change.before['currency']}。"
            db.add(Message(ticket_id=ticket.id, role="operator", kind="notice", body=notice, author_id=actor.id))
            record_audit(db, ticket, actor, "operation.executed",
                         {"proposal_id": proposal.id, "execution_id": execution.id, "result": execution.result})
    else:
        proposal.status = "rejected" if decision == "reject" else "withdrawn"

    proposal.requested_decision = decision
    proposal.decided_by = actor.id
    proposal.decision_reason = reason
    proposal.decided_at = utcnow()
    ticket.updated_at = proposal.decided_at
    record_audit(db, ticket, actor, f"approval.{proposal.status}",
                 {"proposal_id": proposal.id, "reason": reason, "operation": proposal.operation})
    db.flush()
    return operation_view(proposal, execution, ticket)
