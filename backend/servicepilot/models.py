"""Persistent records for the support workspace, execution trace and reviews."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


TICKET_TIME = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")

class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    next_ticket_number: Mapped[int] = mapped_column(default=1001)


class Staff(Base):
    __tablename__ = "staff"
    __table_args__ = (CheckConstraint("role IN ('agent','reviewer')", name="ck_staff_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(16))
    password_hash: Mapped[str] = mapped_column(String(128))


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("workspace_id", "email", name="uq_customers_workspace_email"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    name: Mapped[str] = mapped_column(String(100))
    company: Mapped[str] = mapped_column(String(100))
    plan: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(24))


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint("status IN ('active','expired')", name="ck_subscription_status"),
        CheckConstraint("version > 0", name="ck_subscription_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), unique=True)
    plan: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(24))
    auto_renew: Mapped[bool] = mapped_column(Boolean)
    renews_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_order_customer_created", "customer_id", "created_at"),
        CheckConstraint("amount_cents >= 0", name="ck_order_amount"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    code: Mapped[str] = mapped_column(String(40), unique=True)
    amount_cents: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    version: Mapped[int] = mapped_column(default=1, server_default="1")


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("workspace_id", "slug", name="uq_documents_workspace_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    slug: Mapped[str] = mapped_column(String(70))
    title: Mapped[str] = mapped_column(String(110))
    section: Mapped[str] = mapped_column(String(110))
    excerpt: Mapped[str] = mapped_column(Text)
    keywords: Mapped[list[str]] = mapped_column(JSON)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("workspace_id", "number", name="uq_ticket_workspace_number"),
        Index("ix_ticket_workspace_status_updated", "workspace_id", "status", "updated_at"),
        CheckConstraint("status IN ('open','pending_approval','needs_human','resolved')", name="ck_ticket_status"),
        Index("ix_ticket_workspace_lifecycle_updated", "workspace_id", "lifecycle", "updated_at", "id"),
        Index("ix_ticket_workspace_updated", "workspace_id", "updated_at", "id"),
        CheckConstraint("lifecycle IN ('open','waiting_customer','waiting_staff','reply_sent','confirmed','archived')", name="ck_ticket_lifecycle"),
        CheckConstraint("handling_mode IN ('agent','manual')", name="ck_ticket_handling_mode"),
        CheckConstraint("priority IN ('low','normal','high')", name="ck_ticket_priority"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(24), default="open")
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    lifecycle: Mapped[str] = mapped_column(String(24), default="open", server_default="open")
    handling_mode: Mapped[str] = mapped_column(String(16), default="agent", server_default="agent")
    conversation_version: Mapped[int] = mapped_column(default=1, server_default="1")
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id", name="fk_ticket_assignee"), index=True)
    labels: Mapped[list[str] | None] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow, onupdate=utcnow)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("ticket_id", "idempotency_key", name="uq_run_ticket_key"),
        CheckConstraint("status IN ('succeeded','failed')", name="ck_run_status"),
        CheckConstraint("mode IN ('rules','model')", name="ck_run_mode"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff.id"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(16), default="rules")
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_ticket_id", "ticket_id", "id"),
        CheckConstraint("kind IN ('customer','reply','note','draft','notice')", name="ck_message_kind"),
        CheckConstraint("role IN ('customer','operator','assistant')", name="ck_message_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"))
    role: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16), server_default="note")
    author_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id", name="fk_message_author"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ToolStep(Base):
    __tablename__ = "tool_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "position", name="uq_tool_step_position"),
        CheckConstraint("status IN ('succeeded','failed')", name="ck_tool_step_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    position: Mapped[int]
    tool: Mapped[str] = mapped_column(String(50))
    label: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16))
    input: Mapped[dict] = mapped_column(JSON)
    output: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(160))
    duration_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (UniqueConstraint("run_id", "document_id", name="uq_evidence_run_document"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    title: Mapped[str] = mapped_column(String(110))
    section: Mapped[str] = mapped_column(String(110))
    excerpt: Mapped[str] = mapped_column(Text)


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected','stale')", name="ck_approval_status"),
        CheckConstraint("action = 'pause_renewal'", name="ck_approval_action"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), unique=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("subscriptions.id"), index=True)
    expected_version: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default="pending")
    action: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(400))
    decision_reason: Mapped[str | None] = mapped_column(String(400))
    requested_decision: Mapped[str | None] = mapped_column(String(16))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("staff.id"))
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    decided_at: Mapped[datetime | None]


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_ticket_id", "ticket_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"))
    event: Mapped[str] = mapped_column(String(60))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class CustomerCredential(Base):
    __tablename__ = "customer_credentials"

    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(128))


class CustomerLoginSession(Base):
    __tablename__ = "customer_login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class ReplyDraft(Base):
    __tablename__ = "reply_drafts"
    __table_args__ = (
        CheckConstraint("kind IN ('reply','clarification','handoff')", name="ck_draft_kind"),
        CheckConstraint("state IN ('pending','sent','superseded')", name="ck_draft_state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    runtime_run_id: Mapped[int | None] = mapped_column(unique=True)
    conversation_version: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="pending")
    body: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)


class OperationProposal(Base):
    __tablename__ = "operation_proposals"
    __table_args__ = (
        UniqueConstraint("ticket_id", "request_key", name="uq_operation_ticket_key"),
        Index("ix_operation_ticket_status", "ticket_id", "status"),
        CheckConstraint("status IN ('draft','pending','approved','rejected','withdrawn','stale')", name="ck_operation_status"),
        CheckConstraint("risk IN ('medium','high')", name="ck_operation_risk"),
        CheckConstraint("((subscription_id IS NULL) <> (order_id IS NULL))", name="ck_operation_one_target"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("staff.id"))
    requested_decision: Mapped[str | None] = mapped_column(String(16))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("staff.id"))
    decision_reason: Mapped[str | None] = mapped_column(String(400))
    runtime_run_id: Mapped[int | None] = mapped_column(index=True)
    request_key: Mapped[str] = mapped_column(String(64))
    subscription_id: Mapped[int | None] = mapped_column(ForeignKey("subscriptions.id"))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    expected_version: Mapped[int]
    conversation_version: Mapped[int]
    operation: Mapped[str] = mapped_column(String(40))
    risk: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    reason: Mapped[str] = mapped_column(String(400))
    parameters: Mapped[dict] = mapped_column(JSON)
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(TICKET_TIME)


class OperationExecution(Base):
    __tablename__ = "operation_executions"
    __table_args__ = (CheckConstraint("status IN ('succeeded','failed')", name="ck_execution_status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("operation_proposals.id"), unique=True)
    status: Mapped[str] = mapped_column(String(16))
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (CheckConstraint("amount_cents > 0", name="ck_refund_amount"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("operation_executions.id"), unique=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    amount_cents: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)
