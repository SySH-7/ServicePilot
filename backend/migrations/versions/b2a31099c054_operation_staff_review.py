"""Require separate staff review for Agent-generated operation drafts.

Revision ID: b2a31099c054
Revises: b2a31099c053
"""
from alembic import op


revision = "b2a31099c054"
down_revision = "b2a31099c053"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_operation_status", "operation_proposals", type_="check")
    op.create_check_constraint(
        "ck_operation_status", "operation_proposals",
        "status IN ('draft','pending','approved','rejected','withdrawn','stale')",
    )


def downgrade():
    op.execute("UPDATE operation_proposals SET status = 'stale' WHERE status = 'draft'")
    op.drop_constraint("ck_operation_status", "operation_proposals", type_="check")
    op.create_check_constraint(
        "ck_operation_status", "operation_proposals",
        "status IN ('pending','approved','rejected','withdrawn','stale')",
    )
