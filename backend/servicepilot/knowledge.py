"""Workspace knowledge publishing and lexical passage retrieval."""
import math
import re
from datetime import datetime
from collections import Counter
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, Text, UniqueConstraint, func, or_, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import Actor
from .db import Base, Db, utc_iso, utcnow
from .models import Staff
from .schemas import Input


class KnowledgeArticle(Base):
    __tablename__ = "knowledge_articles"
    __table_args__ = (Index("ix_knowledge_workspace_status", "workspace_id", "status", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"))
    legacy_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), unique=True)
    title: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="draft")
    revision: Mapped[int] = mapped_column(default=1)
    published_revision: Mapped[int | None]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KnowledgeVersion(Base):
    __tablename__ = "knowledge_versions"
    __table_args__ = (UniqueConstraint("article_id", "revision", name="uq_knowledge_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("knowledge_articles.id"))
    revision: Mapped[int]
    title: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(64))
    tags: Mapped[list[str]] = mapped_column(JSON)
    body: Mapped[str] = mapped_column(Text)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


router = APIRouter(prefix="/api/v2/knowledge", tags=["知识库"])


class ArticleInput(Input):
    title: str = Field(min_length=2, max_length=160)
    category: str = Field(default="通用", min_length=1, max_length=64)
    tags: list[str] = Field(default_factory=list, max_length=12)
    body: str = Field(min_length=4, max_length=12000)
    expected_revision: int | None = Field(default=None, ge=1)


class PublishInput(Input):
    status: Literal["draft", "published", "archived"]


def require_reviewer(actor: Staff):
    if actor.role != "reviewer":
        raise HTTPException(403, "此操作需要工作区主管权限")


def article_for(db: Session, actor: Staff, article_id: int, *, lock: bool = False) -> KnowledgeArticle:
    query = select(KnowledgeArticle).where(
        KnowledgeArticle.id == article_id, KnowledgeArticle.workspace_id == actor.workspace_id,
    )
    if lock:
        query = query.with_for_update()
    article = db.scalar(query)
    if article is None:
        raise HTTPException(404, "未找到知识文档")
    return article


def version_query():
    return select(KnowledgeArticle, KnowledgeVersion).join(
        KnowledgeVersion, (KnowledgeVersion.article_id == KnowledgeArticle.id)
        & (KnowledgeVersion.revision == KnowledgeArticle.revision),
    )


def version_view(item: KnowledgeVersion) -> dict:
    return {"revision": item.revision, "title": item.title, "category": item.category,
            "tags": item.tags, "body": item.body, "created_at": utc_iso(item.created_at)}


def article_view(db: Session, article: KnowledgeArticle, *, include_history: bool = False) -> dict:
    versions = select(KnowledgeVersion).where(KnowledgeVersion.article_id == article.id)
    version = db.scalar(versions.where(KnowledgeVersion.revision == article.revision))
    result = {"id": article.id, "status": article.status, "published_revision": article.published_revision,
              "updated_at": utc_iso(article.updated_at), **version_view(version)}
    if include_history:
        result["versions"] = [version_view(item) for item in db.scalars(
            versions.order_by(KnowledgeVersion.revision.desc()).limit(30)
        )]
    return result


def save_version(db: Session, article: KnowledgeArticle, actor: Staff, data: ArticleInput):
    clean_tags = list(dict.fromkeys(tag.strip()[:48] for tag in data.tags if tag.strip()))
    db.add(KnowledgeVersion(
        article_id=article.id, revision=article.revision, title=data.title, category=data.category,
        tags=clean_tags, body=data.body, author_id=actor.id,
    ))


@router.get("")
def articles(actor: Actor, db: Db, q: str = Query(default="", max_length=100),
             category: str | None = Query(default=None, max_length=64),
             status: Literal["draft", "published", "archived"] | None = None,
             page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100)):
    query = version_query().where(KnowledgeArticle.workspace_id == actor.workspace_id)
    if q:
        query = query.where(or_(KnowledgeArticle.title.contains(q, autoescape=True),
                                KnowledgeVersion.body.contains(q, autoescape=True),
                                KnowledgeVersion.category.contains(q, autoescape=True)))
    if category:
        query = query.where(KnowledgeArticle.category == category)
    if status:
        query = query.where(KnowledgeArticle.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(KnowledgeArticle.updated_at.desc(), KnowledgeArticle.id.desc())
                      .offset((page - 1) * page_size).limit(page_size))
    return {"total": total, "page": page, "page_size": page_size, "items": [
        {"id": article.id, "status": article.status, "published_revision": article.published_revision,
         "updated_at": utc_iso(article.updated_at), **version_view(version)} for article, version in rows
    ]}


@router.post("", status_code=201)
def add_article(data: ArticleInput, actor: Actor, db: Db):
    require_reviewer(actor)
    article = KnowledgeArticle(workspace_id=actor.workspace_id, title=data.title, category=data.category)
    db.add(article)
    db.flush()
    save_version(db, article, actor, data)
    db.commit()
    return article_view(db, article, include_history=True)


@router.get("/{article_id}")
def get_article(article_id: int, actor: Actor, db: Db):
    return article_view(db, article_for(db, actor, article_id), include_history=True)


@router.put("/{article_id}")
def edit_article(article_id: int, data: ArticleInput, actor: Actor, db: Db):
    require_reviewer(actor)
    article = article_for(db, actor, article_id, lock=True)
    if data.expected_revision is not None and data.expected_revision != article.revision:
        raise HTTPException(409, "文档已被更新，请刷新并比较新版本")
    article.title, article.category = data.title, data.category
    article.revision += 1
    article.status = "draft"
    article.updated_at = utcnow()
    save_version(db, article, actor, data)
    db.commit()
    return article_view(db, article, include_history=True)


@router.post("/{article_id}/status")
def set_status(article_id: int, data: PublishInput, actor: Actor, db: Db):
    require_reviewer(actor)
    article = article_for(db, actor, article_id, lock=True)
    article.status = data.status
    if data.status == "published":
        article.published_revision = article.revision
    elif data.status == "draft":
        article.published_revision = None
    article.updated_at = utcnow()
    db.commit()
    return article_view(db, article, include_history=True)


_TOKEN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9][a-z0-9_-]*", re.IGNORECASE)
_STOP = {"请帮", "帮我", "可以", "是否", "怎么", "如何", "一下", "什么", "这个", "问题"}


def tokens(text: str) -> list[str]:
    result = []
    for word in _TOKEN.findall(text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff" and len(word) > 1:
            result.extend(word[i:i + 2] for i in range(len(word) - 1) if word[i:i + 2] not in _STOP)
        elif word not in _STOP:
            result.append(word)
    return result


def passages(body: str):
    offset = 0
    for line in body.splitlines(keepends=True):
        cleaned = line.rstrip()
        for position in range(0, len(cleaned), 440):
            snippet = cleaned[position:position + 440]
            if snippet.strip():
                yield offset + position, snippet
        offset += len(line)


def search_knowledge(db: Session, workspace_id: int, query: str) -> list[dict]:
    """Return immutable publication passages, preserving offsets and revision identifiers."""
    words = set(tokens(query))
    if not words:
        return []
    rows = db.execute(select(KnowledgeVersion).join(
        KnowledgeArticle, (KnowledgeArticle.id == KnowledgeVersion.article_id)
        & (KnowledgeArticle.published_revision == KnowledgeVersion.revision),
    ).where(KnowledgeArticle.workspace_id == workspace_id, KnowledgeArticle.status != "archived"))
    indexed = [
        (version, offset, excerpt, Counter(tokens(f"{version.title} {' '.join(version.tags)} {excerpt}")))
        for version in rows.scalars() for offset, excerpt in passages(version.body)
    ]
    if not indexed:
        return []
    sizes = [sum(freq.values()) for _, _, _, freq in indexed]
    average = max(sum(sizes) / len(indexed), 1)
    document_frequency = Counter(word for _, _, _, counts in indexed for word in words & counts.keys())
    ranked = []
    for (version, offset, excerpt, counts), size in zip(indexed, sizes):
        score = sum(
            math.log1p((len(indexed) - document_frequency[word] + 0.5) / (document_frequency[word] + 0.5))
            * counts[word] * 2.2 / (counts[word] + 1.2 * (0.25 + 0.75 * size / average))
            for word in words & counts.keys()
        )
        if score:
            ranked.append((score, version, offset, excerpt))
    ranked.sort(key=lambda item: (-item[0], item[1].article_id, item[2]))
    matched = []
    seen = set()
    for _, version, offset, excerpt in ranked:
        if version.article_id in seen:
            continue
        seen.add(version.article_id)
        matched.append({"document_id": version.article_id, "revision": version.revision,
                        "title": version.title, "section": version.category, "excerpt": excerpt,
                        "start": offset, "end": offset + len(excerpt)})
        if len(matched) == 3:
            break
    return matched
