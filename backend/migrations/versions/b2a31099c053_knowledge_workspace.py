"""Versioned knowledge and workspace audit.

Revision ID: b2a31099c053
Revises: b2a31099c052
"""
from alembic import op
import sqlalchemy as sa

revision = "b2a31099c053"
down_revision = "b2a31099c052"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_articles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("legacy_document_id", sa.Integer(), sa.ForeignKey("documents.id"), unique=True),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("published_revision", sa.Integer()),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_knowledge_workspace_status", "knowledge_articles", ["workspace_id", "status", "id"])
    op.create_table(
        "knowledge_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("knowledge_articles.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("staff.id")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("article_id", "revision", name="uq_knowledge_version"),
    )
    op.create_table(
        "workspace_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("staff.id"), nullable=False),
        sa.Column("event", sa.String(60), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_workspace_event_workspace_id", "workspace_events", ["workspace_id", "id"])
    op.execute("""
        INSERT INTO knowledge_articles (workspace_id, legacy_document_id, title, category,
                                        status, revision, published_revision, updated_at)
        SELECT workspace_id, id, title, '历史政策', 'published', 1, 1, UTC_TIMESTAMP() FROM documents
    """)
    op.execute("""
        INSERT INTO knowledge_versions (article_id, revision, title, category, tags, body, created_at)
        SELECT k.id, 1, d.title, '历史政策', d.keywords, d.excerpt, UTC_TIMESTAMP()
        FROM documents d JOIN knowledge_articles k ON k.legacy_document_id = d.id
    """)


def downgrade():
    op.drop_table("workspace_events")
    op.drop_table("knowledge_versions")
    op.drop_table("knowledge_articles")
