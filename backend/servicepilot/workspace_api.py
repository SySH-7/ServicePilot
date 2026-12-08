"""Staff provisioning, synthetic business records and tenant-scoped reporting."""
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, func, literal_column, or_, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from .auth import Actor, configured_model_admin_emails, hash_password
from .db import Base, Db, utc_iso, utcnow
from .knowledge import require_reviewer
from .models import AuditEvent, Customer, Order, Staff, Subscription, Ticket, Workspace
from .read_models import customer_view, order_view, subscription_view
from .schemas import Input


router = APIRouter(prefix="/api/v2", tags=["客户与管理"])


class WorkspaceEvent(Base):
    __tablename__ = "workspace_events"
    __table_args__ = (Index("ix_workspace_event_workspace_id", "workspace_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff.id"))
    event: Mapped[str] = mapped_column(String(60))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class NewCustomer(Input):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    company: str = Field(default="", max_length=100)
    plan: str = Field(default="Starter", min_length=1, max_length=40)
    portal_password: str | None = Field(default=None, min_length=10, max_length=120)


class NewOrder(Input):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    amount_cents: int = Field(gt=0, le=100_000_000)
    currency: str = Field(default="CNY", pattern=r"^[A-Z]{3}$")
    status: Literal["paid", "pending", "failed"] = "paid"


class NewSubscription(Input):
    plan: str = Field(min_length=1, max_length=40)
    auto_renew: bool = True
    renews_at: datetime | None = None


class NewMember(Input):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=10, max_length=120)
    role: Literal["agent", "reviewer"] = "agent"


class NewWorkspace(Input):
    name: str = Field(min_length=1, max_length=100)
    slug: str = Field(min_length=3, max_length=50, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    admin_email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    admin_password: str = Field(min_length=10, max_length=120)


def event(db: Db, actor: Staff, name: str, details: dict):
    db.add(WorkspaceEvent(workspace_id=actor.workspace_id, actor_id=actor.id, event=name, details=details))


def commit_unique(db: Db):
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "存在重复记录或数据已发生变化") from error


def own_customer(db: Db, actor: Staff, customer_id: int, *, lock: bool = False):
    query = select(Customer).where(Customer.workspace_id == actor.workspace_id, Customer.id == customer_id)
    if lock:
        query = query.with_for_update()
    customer = db.scalar(query)
    if customer is None:
        raise HTTPException(404, "未找到客户")
    return customer


@router.get("/business/customers")
def customers(actor: Actor, db: Db, q: str = Query(default="", max_length=100),
              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    query = select(Customer).where(Customer.workspace_id == actor.workspace_id)
    if q:
        query = query.where(or_(
            Customer.name.contains(q, autoescape=True), Customer.email.contains(q, autoescape=True),
            Customer.company.contains(q, autoescape=True),
        ))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(Customer.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"items": [customer_view(item) for item in rows], "total": total, "page": page, "page_size": page_size}


@router.post("/business/customers", status_code=201)
def create_customer(data: NewCustomer, actor: Actor, db: Db):
    from .models import CustomerCredential

    require_reviewer(actor)
    customer = Customer(
        workspace_id=actor.workspace_id, name=data.name, email=data.email.lower(),
        company=data.company, plan=data.plan, status="active",
    )
    db.add(customer)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "工作区已有同邮箱客户") from error
    if data.portal_password:
        db.add(CustomerCredential(customer_id=customer.id, password_hash=hash_password(data.portal_password)))
    event(db, actor, "customer.created", {"customer_id": customer.id})
    commit_unique(db)
    return customer_view(customer)


@router.get("/business/customers/{customer_id}")
def customer_detail(customer_id: int, actor: Actor, db: Db):
    from .models import Refund

    customer = own_customer(db, actor, customer_id)
    subscription = db.scalar(select(Subscription).where(Subscription.customer_id == customer.id))
    orders = db.scalars(select(Order).where(Order.customer_id == customer.id)
                        .order_by(Order.created_at.desc(), Order.id.desc()).limit(100))
    refunds = db.execute(select(Refund, Order).join(Order, Order.id == Refund.order_id)
                         .where(Order.customer_id == customer.id).order_by(Refund.id.desc()).limit(100))
    return {"customer": customer_view(customer), "subscription": subscription_view(subscription) if subscription else None,
            "orders": [order_view(item) for item in orders],
            "refunds": [{"id": refund.id, "order_id": order.id, "order_code": order.code,
                         "amount_cents": refund.amount_cents, "currency": order.currency}
                        for refund, order in refunds]}


@router.post("/business/customers/{customer_id}/orders", status_code=201)
def create_order(customer_id: int, data: NewOrder, actor: Actor, db: Db):
    require_reviewer(actor)
    customer = own_customer(db, actor, customer_id, lock=True)
    order = Order(customer_id=customer.id, **data.model_dump())
    db.add(order)
    event(db, actor, "synthetic_order.created", {"customer_id": customer.id, "order_code": data.code})
    commit_unique(db)
    return order_view(order)


@router.put("/business/customers/{customer_id}/subscription", status_code=201)
def create_subscription(customer_id: int, data: NewSubscription, actor: Actor, db: Db):
    require_reviewer(actor)
    customer = own_customer(db, actor, customer_id, lock=True)
    if db.scalar(select(Subscription.id).where(Subscription.customer_id == customer.id)) is not None:
        raise HTTPException(409, "客户已有订阅，续费状态变更请走审批")
    renews_at = data.renews_at
    if renews_at and renews_at.tzinfo is not None:
        renews_at = renews_at.astimezone(UTC).replace(tzinfo=None)
    subscription = Subscription(customer_id=customer.id, plan=data.plan, status="active",
                                auto_renew=data.auto_renew, renews_at=renews_at)
    db.add(subscription)
    customer.plan = data.plan
    event(db, actor, "synthetic_subscription.created", {"customer_id": customer.id})
    commit_unique(db)
    return subscription_view(subscription)


def prevent_claiming_model_admin(email: str):
    if email.casefold() in configured_model_admin_emails():
        raise HTTPException(403, "该邮箱需要由部署管理员配置账户")


def member_view(row: Staff) -> dict:
    return {"id": row.id, "name": row.name, "email": row.email, "role": row.role}


@router.get("/admin/workspace")
def workspace(actor: Actor, db: Db):
    tenant = db.get(Workspace, actor.workspace_id)
    return {"id": tenant.id, "name": tenant.name, "slug": tenant.slug}


@router.get("/admin/members")
def members(actor: Actor, db: Db):
    records = db.scalars(select(Staff).where(Staff.workspace_id == actor.workspace_id).order_by(Staff.id))
    return {"items": [member_view(item) for item in records]}


@router.post("/admin/members", status_code=201)
def add_member(data: NewMember, actor: Actor, db: Db):
    require_reviewer(actor)
    prevent_claiming_model_admin(data.email)
    member = Staff(workspace_id=actor.workspace_id, email=data.email.lower(), name=data.name, role=data.role,
                   password_hash=hash_password(data.password))
    db.add(member)
    event(db, actor, "member.created", {"email": member.email, "role": member.role})
    commit_unique(db)
    return member_view(member)


def provision_workspace(db: Db, data: NewWorkspace):
    tenant = Workspace(name=data.name, slug=data.slug)
    db.add(tenant)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "工作区标识已存在") from error
    first_reviewer = Staff(
        workspace_id=tenant.id, name=data.name, email=data.admin_email.lower(), role="reviewer",
        password_hash=hash_password(data.admin_password),
    )
    db.add(first_reviewer)
    return tenant, first_reviewer


@router.post("/admin/workspaces", status_code=201)
def add_workspace(data: NewWorkspace, actor: Actor, db: Db):
    require_reviewer(actor)
    prevent_claiming_model_admin(data.admin_email)
    tenant, first_reviewer = provision_workspace(db, data)
    event(db, actor, "workspace.provisioned", {"workspace_id": tenant.id, "slug": tenant.slug})
    commit_unique(db)
    return {"id": tenant.id, "slug": tenant.slug, "name": tenant.name, "admin": member_view(first_reviewer)}


@router.get("/admin/audit")
def audit(actor: Actor, db: Db, q: str = Query(default="", max_length=100),
          page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    from sqlalchemy import literal

    workspace_events = select(
        WorkspaceEvent.id, literal("workspace").label("scope"), WorkspaceEvent.event, Staff.name.label("actor"),
        WorkspaceEvent.created_at, WorkspaceEvent.details, literal(None).label("ticket_id"),
    ).join(Staff, Staff.id == WorkspaceEvent.actor_id).where(WorkspaceEvent.workspace_id == actor.workspace_id)
    ticket_events = select(
        AuditEvent.id, literal("ticket").label("scope"), AuditEvent.event, Staff.name.label("actor"),
        AuditEvent.created_at, AuditEvent.details, AuditEvent.ticket_id,
    ).join(Ticket, Ticket.id == AuditEvent.ticket_id).outerjoin(Staff, Staff.id == AuditEvent.actor_id).where(
        Ticket.workspace_id == actor.workspace_id,
    )
    audit_rows = union_all(workspace_events, ticket_events).subquery()
    query = select(audit_rows)
    if q:
        query = query.where(or_(audit_rows.c.event.contains(q, autoescape=True),
                                audit_rows.c.actor.contains(q, autoescape=True)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(audit_rows.c.created_at.desc(), audit_rows.c.id.desc(), audit_rows.c.scope)
                      .offset((page - 1) * page_size).limit(page_size)).mappings()
    return {"total": total, "items": [{**row, "created_at": utc_iso(row["created_at"])} for row in rows]}


@router.get("/admin/overview")
def overview(actor: Actor, db: Db):
    from .models import OperationExecution, OperationProposal
    from .runtime_models import RuntimeEvent, RuntimeRun

    by_status = dict(db.execute(select(Ticket.lifecycle, func.count()).where(
        Ticket.workspace_id == actor.workspace_id,
    ).group_by(Ticket.lifecycle)).all())
    waiting = db.scalar(select(func.count()).select_from(OperationProposal).join(
        Ticket, Ticket.id == OperationProposal.ticket_id,
    ).where(Ticket.workspace_id == actor.workspace_id, OperationProposal.status == "pending"))
    overdue = db.scalar(select(func.count()).select_from(Ticket).where(
        Ticket.workspace_id == actor.workspace_id, Ticket.lifecycle.in_(("open", "waiting_staff")),
        Ticket.created_at < utcnow() - timedelta(hours=24),
    ))
    run_states = dict(db.execute(select(RuntimeRun.status, func.count()).where(
        RuntimeRun.workspace_id == actor.workspace_id,
    ).group_by(RuntimeRun.status)).all())
    terminal = sum(run_states.get(state, 0) for state in ("succeeded", "failed", "cancelled", "timed_out"))
    measured = db.execute(select(
        func.sum(RuntimeRun.input_tokens), func.sum(RuntimeRun.output_tokens),
        func.avg(func.timestampdiff(literal_column("SECOND"), RuntimeRun.started_at, RuntimeRun.finished_at)),
    ).where(RuntimeRun.workspace_id == actor.workspace_id)).one()
    tool_failures = db.scalar(select(func.count()).select_from(RuntimeEvent).join(
        RuntimeRun, RuntimeRun.id == RuntimeEvent.run_id,
    ).where(RuntimeRun.workspace_id == actor.workspace_id, RuntimeEvent.kind == "tool.failed"))
    operations = dict(db.execute(select(OperationExecution.status, func.count()).join(
        OperationProposal, OperationProposal.id == OperationExecution.proposal_id,
    ).join(Ticket, Ticket.id == OperationProposal.ticket_id).where(
        Ticket.workspace_id == actor.workspace_id,
    ).group_by(OperationExecution.status)).all())
    manual = db.scalar(select(func.count()).select_from(Ticket).where(
        Ticket.workspace_id == actor.workspace_id, Ticket.handling_mode == "manual",
    ))
    return {"tickets": sum(by_status.values()), "by_status": by_status,
            "pending_approvals": waiting, "overdue": overdue, "manual": manual,
            "runs": {"by_status": run_states,
                     "success_rate": run_states.get("succeeded", 0) / terminal if terminal else None,
                     "average_duration_seconds": float(measured[2]) if measured[2] is not None else None,
                     "input_tokens": int(measured[0]) if measured[0] is not None else None,
                     "output_tokens": int(measured[1]) if measured[1] is not None else None,
                     "tool_failures": tool_failures},
            "operations": operations,
            "definitions": {
                "overdue": "已创建超过 24 小时且处于开放或待客服状态的工单",
                "success_rate": "成功运行数 ÷ 已结束运行数，包括取消及超时",
                "tokens": "已收到的提供方用量之和，缺失保持为空",
            }}
