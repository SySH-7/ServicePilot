"""Add customer identity, durable conversation and governed operations.

Revision ID: b2a31099c051
Revises: 1b3b003e3cd0
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "b2a31099c051"
down_revision = "1b3b003e3cd0"
branch_labels = None
depends_on = None

TICKET_TIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


def upgrade():
    op.add_column("orders", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("tickets", sa.Column("lifecycle", sa.String(24), server_default="open", nullable=False))
    op.add_column("tickets", sa.Column("handling_mode", sa.String(16), server_default="agent", nullable=False))
    op.add_column("tickets", sa.Column("conversation_version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("tickets", sa.Column("assignee_id", sa.Integer(), nullable=True))
    op.add_column("tickets", sa.Column("labels", sa.JSON(), nullable=True))
    op.create_index("ix_tickets_assignee_id", "tickets", ["assignee_id"])
    op.create_index("ix_ticket_workspace_lifecycle_updated", "tickets", ["workspace_id", "lifecycle", "updated_at", "id"])
    op.create_index("ix_ticket_workspace_updated", "tickets", ["workspace_id", "updated_at", "id"])
    op.create_foreign_key("fk_ticket_assignee", "tickets", "staff", ["assignee_id"], ["id"])
    op.create_check_constraint("ck_ticket_lifecycle", "tickets", "lifecycle IN ('open','waiting_customer','waiting_staff','reply_sent','confirmed','archived')")
    op.create_check_constraint("ck_ticket_handling_mode", "tickets", "handling_mode IN ('agent','manual')")
    op.execute("UPDATE tickets SET lifecycle = CASE status WHEN 'resolved' THEN 'archived' WHEN 'needs_human' THEN 'waiting_staff' WHEN 'pending_approval' THEN 'waiting_staff' ELSE 'open' END")
    op.add_column("messages", sa.Column("kind", sa.String(16), server_default="note", nullable=False))
    op.add_column("messages", sa.Column("author_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_message_author", "messages", "staff", ["author_id"], ["id"])
    op.create_check_constraint("ck_message_kind", "messages", "kind IN ('customer','reply','note','draft','notice')")
    op.execute("UPDATE messages SET kind = CASE role WHEN 'customer' THEN 'customer' WHEN 'assistant' THEN 'draft' ELSE 'note' END")

    op.create_table(
        "customer_credentials",
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), primary_key=True),
        sa.Column("password_hash", sa.String(128), nullable=False),
    )
    op.create_table(
        "customer_login_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), index=True, nullable=False),
        sa.Column("expires_at", sa.DateTime(), index=True, nullable=False),
    )
    op.create_table(
        "reply_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), index=True, nullable=False),
        sa.Column("runtime_run_id", sa.Integer(), unique=True, nullable=True),
        sa.Column("conversation_version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("created_at", TICKET_TIME, nullable=False),
        sa.CheckConstraint("kind IN ('reply','clarification','handoff')", name="ck_draft_kind"),
        sa.CheckConstraint("state IN ('pending','sent','superseded')", name="ck_draft_state"),
    )
    op.create_table(
        "operation_proposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("staff.id"), nullable=False),
        sa.Column("requested_decision", sa.String(16), nullable=True),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("staff.id"), nullable=True),
        sa.Column("decision_reason", sa.String(400), nullable=True),
        sa.Column("runtime_run_id", sa.Integer(), index=True, nullable=True),
        sa.Column("request_key", sa.String(64), nullable=False),
        sa.Column("subscription_id", sa.Integer(), sa.ForeignKey("subscriptions.id"), nullable=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=True),
        sa.Column("expected_version", sa.Integer(), nullable=False),
        sa.Column("conversation_version", sa.Integer(), nullable=False),
        sa.Column("operation", sa.String(40), nullable=False),
        sa.Column("risk", sa.String(12), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(400), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("before", sa.JSON(), nullable=False),
        sa.Column("after", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("created_at", TICKET_TIME, nullable=False),
        sa.Column("decided_at", TICKET_TIME, nullable=True),
        sa.UniqueConstraint("ticket_id", "request_key", name="uq_operation_ticket_key"),
        sa.CheckConstraint("status IN ('pending','approved','rejected','withdrawn','stale')", name="ck_operation_status"),
        sa.CheckConstraint("risk IN ('medium','high')", name="ck_operation_risk"),
        sa.CheckConstraint("((subscription_id IS NULL) <> (order_id IS NULL))", name="ck_operation_one_target"),
    )
    op.create_index("ix_operation_ticket_status", "operation_proposals", ["ticket_id", "status"])
    op.create_table(
        "operation_executions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposal_id", sa.Integer(), sa.ForeignKey("operation_proposals.id"), unique=True, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", TICKET_TIME, nullable=False),
        sa.CheckConstraint("status IN ('succeeded','failed')", name="ck_execution_status"),
    )
    op.create_table(
        "refunds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("execution_id", sa.Integer(), sa.ForeignKey("operation_executions.id"), unique=True, nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), index=True, nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("created_at", TICKET_TIME, nullable=False),
        sa.CheckConstraint("amount_cents > 0", name="ck_refund_amount"),
    )
    op.execute("""
        INSERT INTO operation_proposals (
            ticket_id, requested_by, requested_decision, decided_by, decision_reason, request_key,
            subscription_id, expected_version, conversation_version, operation, risk, status, reason,
            parameters, `before`, `after`, evidence, created_at, decided_at
        )
        SELECT a.ticket_id, r.actor_id, a.requested_decision, a.decided_by,
            CASE WHEN a.status = 'pending' THEN '历史审批需按新版规则重新核对和提交' ELSE a.decision_reason END,
            SHA2(CONCAT('legacy-approval:', a.id), 256), a.subscription_id, a.expected_version,
            t.conversation_version, a.action, 'medium', CASE WHEN a.status = 'pending' THEN 'stale' ELSE a.status END, a.reason, JSON_OBJECT(), a.`before`,
            a.`after`,
            COALESCE((
                SELECT JSON_ARRAYAGG(JSON_OBJECT(
                    'document_id', e.document_id, 'title', e.title, 'section', e.section, 'excerpt', e.excerpt
                )) FROM evidence e WHERE e.run_id = a.run_id
            ), JSON_ARRAY()),
            a.created_at, CASE WHEN a.status = 'pending' THEN UTC_TIMESTAMP(6) ELSE a.decided_at END
        FROM approvals a
        JOIN runs r ON r.id = a.run_id
        JOIN tickets t ON t.id = a.ticket_id
    """)
    op.execute("""
        INSERT INTO operation_executions (proposal_id, status, result, created_at)
        SELECT p.id, 'succeeded', p.`after`, COALESCE(p.decided_at, p.created_at)
        FROM operation_proposals p WHERE p.status = 'approved'
    """)


def downgrade():
    op.drop_table("refunds")
    op.drop_table("operation_executions")
    op.drop_table("operation_proposals")
    op.drop_table("reply_drafts")
    op.drop_table("customer_login_sessions")
    op.drop_table("customer_credentials")
    op.drop_constraint("ck_message_kind", "messages", type_="check")
    op.drop_constraint("fk_message_author", "messages", type_="foreignkey")
    op.drop_column("messages", "author_id")
    op.drop_column("messages", "kind")
    op.drop_constraint("ck_ticket_lifecycle", "tickets", type_="check")
    op.drop_constraint("ck_ticket_handling_mode", "tickets", type_="check")
    op.drop_constraint("fk_ticket_assignee", "tickets", type_="foreignkey")
    op.drop_index("ix_tickets_assignee_id", table_name="tickets")
    op.drop_index("ix_ticket_workspace_lifecycle_updated", table_name="tickets")
    op.drop_index("ix_ticket_workspace_updated", table_name="tickets")
    op.drop_column("tickets", "labels")
    op.drop_column("tickets", "assignee_id")
    op.drop_column("tickets", "conversation_version")
    op.drop_column("tickets", "handling_mode")
    op.drop_column("tickets", "lifecycle")
    op.drop_column("orders", "version")
