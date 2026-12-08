"""Shared request validation and public API response shapes."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


TicketStatus = Literal["open", "pending_approval", "needs_human", "resolved"]
Priority = Literal["low", "normal", "high"]


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class LoginInput(Input):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=120)


class TicketInput(Input):
    customer_id: int = Field(gt=0)
    title: str = Field(min_length=2, max_length=160)
    body: str = Field(min_length=2, max_length=3000)
    priority: Priority = "normal"


class RunInput(Input):
    question: str = Field(min_length=2, max_length=3000)


class TransitionInput(Input):
    status: TicketStatus


class DecisionInput(Input):
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=2, max_length=400)


class ActorView(BaseModel):
    id: int
    email: str
    name: str
    role: Literal["agent", "reviewer"]
    workspace: str


class CustomerView(BaseModel):
    id: int
    name: str
    email: str
    company: str
    plan: str
    status: str


class SubscriptionView(BaseModel):
    id: int
    plan: str
    status: str
    auto_renew: bool
    renews_at: str | None


class OrderView(BaseModel):
    id: int
    code: str
    amount_cents: int
    currency: str
    status: str
    created_at: str


class DocumentView(BaseModel):
    id: int
    title: str
    section: str
    excerpt: str


class EvidenceView(BaseModel):
    document_id: int
    title: str
    section: str
    excerpt: str


class MessageView(BaseModel):
    id: int
    role: Literal["customer", "operator", "assistant"]
    body: str
    created_at: str
    run_id: int | None


class ToolView(BaseModel):
    id: int
    position: int
    tool: str
    label: str
    status: Literal["succeeded", "failed"]
    input: dict[str, Any]
    output: dict[str, Any] | None
    error: str | None
    duration_ms: int
    created_at: str


class RunView(BaseModel):
    id: int
    status: Literal["succeeded", "failed"]
    mode: Literal["rules", "model"]
    question: str
    answer: str
    created_at: str
    finished_at: str | None
    steps: list[ToolView]
    evidence: list[EvidenceView]


class ApprovalView(BaseModel):
    id: int
    run_id: int
    status: Literal["pending", "approved", "rejected", "stale"]
    action: Literal["pause_renewal"]
    title: str
    reason: str
    decision_reason: str | None
    created_at: str
    decided_at: str | None
    before: dict[str, Any]
    after: dict[str, Any]


class AuditView(BaseModel):
    id: int
    event: str
    actor: str
    details: dict[str, Any]
    created_at: str


class TicketSummary(BaseModel):
    id: int
    code: str
    title: str
    status: TicketStatus
    priority: Priority
    created_at: str
    updated_at: str
    customer: CustomerView


class TicketView(TicketSummary):
    messages: list[MessageView]
    runs: list[RunView]
    approvals: list[ApprovalView]
    subscription: SubscriptionView | None
    order: OrderView | None
    audit: list[AuditView]
