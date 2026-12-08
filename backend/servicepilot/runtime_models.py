"""Persistent per-workspace model settings and durable Agent execution."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow
from .models import TICKET_TIME


class ModelConfig(Base):
    __tablename__ = "model_configs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_model_workspace_name"),
        UniqueConstraint("workspace_id", "active_slot", name="uq_model_workspace_active"),
        CheckConstraint("active_slot IS NULL OR active_slot = 1", name="ck_model_active_slot"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(80))
    provider: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(String(400))
    model: Mapped[str] = mapped_column(String(160))
    encrypted_key: Mapped[str | None] = mapped_column(Text)
    temperature: Mapped[float] = mapped_column(Float)
    max_tokens: Mapped[int]
    timeout_seconds: Mapped[int]
    fallback_rules: Mapped[bool] = mapped_column(Boolean)
    token_budget: Mapped[int]
    active_slot: Mapped[int | None]
    tool_calling_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    revision: Mapped[int] = mapped_column(default=1)
    last_test_at: Mapped[datetime | None] = mapped_column(TICKET_TIME)


class RuntimeRun(Base):
    __tablename__ = "runtime_runs"
    __table_args__ = (
        UniqueConstraint("ticket_id", "idempotency_key", name="uq_runtime_ticket_key"),
        Index("ix_runtime_workspace_created", "workspace_id", "created_at", "id"),
        Index("ix_runtime_dispatch", "status", "lease_expires_at", "id"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelled','timed_out')",
            name="ck_runtime_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"))
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff.id"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    instruction: Mapped[str] = mapped_column(Text)
    retry_of_id: Mapped[int | None] = mapped_column(ForeignKey("runtime_runs.id"))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    mode: Mapped[str | None] = mapped_column(String(16))
    model_id: Mapped[int | None] = mapped_column(ForeignKey("model_configs.id"))
    model_name: Mapped[str | None] = mapped_column(String(160))
    result_kind: Mapped[str | None] = mapped_column(String(20))
    output: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(String(240))
    draft_id: Mapped[int | None]
    proposal_id: Mapped[int | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    estimated_tokens: Mapped[int] = mapped_column(default=0)
    usage_complete: Mapped[bool | None] = mapped_column(Boolean)
    tool_count: Mapped[int] = mapped_column(default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_token: Mapped[str | None] = mapped_column(String(32))
    lease_expires_at: Mapped[datetime | None] = mapped_column(TICKET_TIME)
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(TICKET_TIME)
    finished_at: Mapped[datetime | None] = mapped_column(TICKET_TIME)


class RuntimeEvent(Base):
    __tablename__ = "runtime_events"
    __table_args__ = (Index("ix_runtime_event_cursor", "run_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runtime_runs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(48))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(TICKET_TIME, default=utcnow)
