"""Typed, tenant-bound read tools and non-executing business proposals."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, select

from .db import SessionLocal, utc_iso
from .models import Customer, Order, Refund, Subscription


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class SearchInput(ToolArguments):
    query: str = Field(min_length=2, max_length=280)


class SearchMatch(BaseModel):
    citation: str
    document_id: int
    revision: int
    title: str
    section: str
    excerpt: str
    start: int
    end: int


class SearchOutput(BaseModel):
    matches: list[SearchMatch]


class AccountOutput(BaseModel):
    name: str
    company: str
    status: str
    plan: str


class SubscriptionOutput(BaseModel):
    found: bool
    plan: str | None = None
    status: str | None = None
    auto_renew: bool | None = None
    renews_at: str | None = None


class OrderInput(ToolArguments):
    order_code: str | None = Field(default=None, min_length=2, max_length=40)
    limit: int = Field(default=6, ge=1, le=10)


class OrderSummary(BaseModel):
    order_id: int
    code: str
    status: str
    amount_cents: int
    refunded_cents: int
    currency: str
    created_at: str


class OrderOutput(BaseModel):
    orders: list[OrderSummary]


class ProposalInput(ToolArguments):
    operation: Literal["pause_renewal", "resume_renewal", "refund_order"]
    reason: str = Field(min_length=2, max_length=360)
    order_id: int | None = Field(default=None, gt=0)
    amount_cents: int | None = Field(default=None, gt=0, le=100_000_000)

    @model_validator(mode="after")
    def validate_target(self):
        if self.operation == "refund_order":
            if self.order_id is None or self.amount_cents is None:
                raise ValueError("退款需要明确的订单和金额")
        elif self.order_id is not None or self.amount_cents is not None:
            raise ValueError("续费变更无需订单或金额")
        return self


class DraftInput(ToolArguments):
    reason: str = Field(min_length=2, max_length=300)


class ClarificationInput(ToolArguments):
    question: str = Field(min_length=2, max_length=300)


class DecisionOutput(BaseModel):
    accepted: bool
    status: str


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: type[BaseModel]
    result: type[BaseModel]
    risk: Literal["read", "draft", "approval"]
    executor: Callable
    roles: frozenset[str] = frozenset({"agent", "reviewer"})

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name, "description": self.description,
                "parameters": self.parameters.model_json_schema(),
            },
        }


@dataclass
class ToolState:
    workspace_id: int
    customer_id: int
    actor_role: str
    evidence: dict[str, dict] = field(default_factory=dict)
    orders: dict[int, dict] = field(default_factory=dict)
    subscription: SubscriptionOutput | None = None
    account: dict | None = None
    proposal: dict | None = None
    clarification: str | None = None
    handoff: str | None = None


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _search(state: ToolState, args: SearchInput) -> SearchOutput:
    from .knowledge import search_knowledge

    with SessionLocal() as db:
        matches = search_knowledge(db, state.workspace_id, args.query)
    result = []
    for match in matches[:5]:
        doc_id = match["document_id"]
        version = match["revision"]
        snippet = match["excerpt"][:750]
        ref = SearchMatch(
            citation=f"K{doc_id}v{version}", document_id=doc_id, revision=version,
            title=match["title"], section=match["section"], excerpt=snippet,
            start=match["start"], end=match["start"] + len(snippet),
        )
        state.evidence[ref.citation] = ref.model_dump()
        result.append(ref)
    return SearchOutput(matches=result)


def _account(state: ToolState, _args: ToolArguments) -> AccountOutput:
    with SessionLocal() as db:
        row = db.scalar(select(Customer).where(
            Customer.workspace_id == state.workspace_id, Customer.id == state.customer_id,
        ))
        if row is None:
            raise ToolError("account_unavailable", "客户账户不可用")
        result = AccountOutput(name=row.name, company=row.company, status=row.status, plan=row.plan)
    state.account = result.model_dump()
    return result


def _subscription(state: ToolState, _args: ToolArguments) -> SubscriptionOutput:
    with SessionLocal() as db:
        row = db.scalar(select(Subscription).join(Customer, Customer.id == Subscription.customer_id).where(
            Customer.workspace_id == state.workspace_id, Customer.id == state.customer_id,
        ))
        if row is None:
            return SubscriptionOutput(found=False)
        result = SubscriptionOutput(
            found=True, plan=row.plan, status=row.status, auto_renew=row.auto_renew, renews_at=utc_iso(row.renews_at),
        )
    state.subscription = result
    return result


def _orders(state: ToolState, args: OrderInput) -> OrderOutput:
    refunded = select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
        Refund.order_id == Order.id,
    ).scalar_subquery()
    stmt = select(Order, refunded).join(Customer, Customer.id == Order.customer_id).where(
        Customer.workspace_id == state.workspace_id, Customer.id == state.customer_id,
    )
    if args.order_code:
        stmt = stmt.where(Order.code == args.order_code)
    with SessionLocal() as db:
        orders = [
            OrderSummary(
                order_id=row.id, code=row.code, status=row.status, amount_cents=row.amount_cents,
                refunded_cents=int(refunded_cents), currency=row.currency, created_at=utc_iso(row.created_at),
            )
            for row, refunded_cents in db.execute(stmt.order_by(Order.created_at.desc(), Order.id.desc()).limit(args.limit))
        ]
    state.orders.update({order.order_id: order.model_dump() for order in orders})
    return OrderOutput(orders=orders)


def _propose(state: ToolState, args: ProposalInput) -> DecisionOutput:
    if state.proposal is not None or state.clarification or state.handoff:
        raise ToolError("decision_exists", "此轮已有决策")
    if not state.evidence:
        raise ToolError("missing_evidence", "请先检索适用的业务政策")
    if args.operation == "refund_order":
        order = state.orders.get(args.order_id)
        if not order or order["status"] != "paid":
            raise ToolError("order_unverified", "请先核验工单客户的已支付订单")
        if args.amount_cents > order["amount_cents"] - order["refunded_cents"]:
            raise ToolError("refund_limit", "拟退款金额大于剩余可退金额")
        parameters = {"order_id": args.order_id, "amount_cents": args.amount_cents}
    else:
        if not state.subscription or state.subscription.status != "active":
            raise ToolError("subscription_unverified", "请先核验有效订阅")
        desired = args.operation == "resume_renewal"
        if state.subscription.auto_renew == desired:
            raise ToolError("unchanged", "订阅已是目标状态")
        parameters = {}
    state.proposal = {"operation": args.operation, "parameters": parameters, "reason": args.reason}
    return DecisionOutput(accepted=True, status="draft_proposal_only")


def _clarify(state: ToolState, args: ClarificationInput) -> DecisionOutput:
    state.proposal = None
    state.clarification = args.question
    return DecisionOutput(accepted=True, status="draft_clarification")


def _handoff(state: ToolState, args: DraftInput) -> DecisionOutput:
    state.proposal = None
    state.handoff = args.reason
    return DecisionOutput(accepted=True, status="staff_handoff")


TOOLS = {
    spec.name: spec for spec in (
        ToolSpec("search_knowledge", "在当前工作区搜索业务政策，返回可引用的证据。", SearchInput, SearchOutput, "read", _search),
        ToolSpec("get_account", "核对当前工单客户的账户状态和方案。", ToolArguments, AccountOutput, "read", _account),
        ToolSpec("get_subscription", "核对当前工单客户的订阅与自动续费。", ToolArguments, SubscriptionOutput, "read", _subscription),
        ToolSpec("list_orders", "查询当前工单客户的近期订单，可按订单号筛选。金额单位为分。", OrderInput, OrderOutput, "read", _orders),
        ToolSpec("propose_operation", "生成待审批业务提案。须先查政策依据和目标业务记录，不会执行。", ProposalInput, DecisionOutput, "approval", _propose),
        ToolSpec("request_clarification", "请求客服向客户发送具体澄清问题。", ClarificationInput, DecisionOutput, "draft", _clarify),
        ToolSpec("handoff_to_staff", "提交人工处理理由。", DraftInput, DecisionOutput, "draft", _handoff),
    )
}


def available_tools(role: str) -> list[dict]:
    return [spec.schema() for spec in TOOLS.values() if role in spec.roles]


def checked_arguments(name: str, raw: str, actor_role: str) -> ToolArguments:
    spec = TOOLS.get(name)
    if spec is None or actor_role not in spec.roles:
        raise ToolError("tool_not_allowed", "工具未授权")
    try:
        value = json.loads(raw)
        return spec.parameters.model_validate(value)
    except (ValueError, ValidationError) as exc:
        raise ToolError("invalid_parameters", "工具参数无效") from exc


def invoke_tool(name: str, args: ToolArguments, state: ToolState) -> dict:
    spec = TOOLS[name]
    result = spec.executor(state, args)
    return spec.result.model_validate(result).model_dump()
