"""Add workspace-scoped model configuration, leased runs and replayable events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql


revision = "b2a31099c052"
down_revision = "b2a31099c051"
branch_labels = None
depends_on = None


time = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


def upgrade():
    op.create_table(
        "model_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("base_url", sa.String(400), nullable=False),
        sa.Column("model", sa.String(160), nullable=False),
        sa.Column("encrypted_key", sa.Text()),
        sa.Column("temperature", sa.Float(), nullable=False),
        sa.Column("max_tokens", sa.Integer(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("fallback_rules", sa.Boolean(), nullable=False),
        sa.Column("token_budget", sa.Integer(), nullable=False),
        sa.Column("active_slot", sa.Integer()),
        sa.Column("tool_calling_verified", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("last_test_at", time),
        sa.UniqueConstraint("workspace_id", "name", name="uq_model_workspace_name"),
        sa.UniqueConstraint("workspace_id", "active_slot", name="uq_model_workspace_active"),
        sa.CheckConstraint("active_slot IS NULL OR active_slot = 1", name="ck_model_active_slot"),
    )
    op.create_table(
        "runtime_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("staff.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("retry_of_id", sa.Integer(), sa.ForeignKey("runtime_runs.id")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("mode", sa.String(16)),
        sa.Column("model_id", sa.Integer(), sa.ForeignKey("model_configs.id")),
        sa.Column("model_name", sa.String(160)),
        sa.Column("result_kind", sa.String(20)),
        sa.Column("output", sa.Text()),
        sa.Column("error_code", sa.String(40)),
        sa.Column("error_message", sa.String(240)),
        sa.Column("draft_id", sa.Integer()),
        sa.Column("proposal_id", sa.Integer()),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("estimated_tokens", sa.Integer(), nullable=False),
        sa.Column("usage_complete", sa.Boolean()),
        sa.Column("tool_count", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("lease_token", sa.String(32)),
        sa.Column("lease_expires_at", time),
        sa.Column("created_at", time, nullable=False),
        sa.Column("started_at", time),
        sa.Column("finished_at", time),
        sa.UniqueConstraint("ticket_id", "idempotency_key", name="uq_runtime_ticket_key"),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelled','timed_out')", name="ck_runtime_status",
        ),
    )
    op.create_index("ix_runtime_workspace_created", "runtime_runs", ["workspace_id", "created_at", "id"])
    op.create_index("ix_runtime_dispatch", "runtime_runs", ["status", "lease_expires_at", "id"])
    op.create_table(
        "runtime_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("runtime_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", time, nullable=False),
    )
    op.create_index("ix_runtime_event_cursor", "runtime_events", ["run_id", "id"])


def downgrade():
    op.drop_table("runtime_events")
    op.drop_table("runtime_runs")
    op.drop_table("model_configs")
