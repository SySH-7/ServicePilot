"""Retain MySQL microseconds for queue ordering."""

from alembic import op
from sqlalchemy.dialects import mysql


revision = "1b3b003e3cd0"
down_revision = "cfe8a62d9fd2"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().dialect.name == "mysql":
        for column in ("created_at", "updated_at"):
            op.alter_column(
                "tickets", column, existing_type=mysql.DATETIME(),
                type_=mysql.DATETIME(fsp=6), existing_nullable=False,
            )


def downgrade():
    if op.get_context().dialect.name == "mysql":
        for column in ("created_at", "updated_at"):
            op.alter_column(
                "tickets", column, existing_type=mysql.DATETIME(fsp=6),
                type_=mysql.DATETIME(), existing_nullable=False,
            )
