"""Install only synthetic workspaces and demonstrate the workflow with actual service calls."""

import os
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import hash_password
from .db import engine, utcnow
from .models import Customer, Document, Order, Staff, Subscription, Workspace
from .schemas import TicketInput
from .tickets import create_ticket, execute_run, transition_ticket


DEMO_PASSWORD = "PilotDemo!2026"
DOCUMENTS = [
    (
        "renewal-policy", "订阅续费与变更", "§ 2.1 自动续费暂停",
        "客户明确要求时，可将自动续费关闭。当前订阅权益持续到期，不自动发起新账期扣款。改动需要审核员批准。",
        ["自动续费", "关闭自动续费", "续费", "暂停", "到期", "订阅", "renew", "subscription"],
    ),
    (
        "billing-verification", "订单与计费核对", "§ 3.2 扣款与退款咨询",
        "先核对最近一笔订单的编号、状态和币种。重复扣款、退款或订单状态不一致时，由人工继续核查。",
        ["订单", "账单", "扣款", "扣费", "退款", "退费", "支付", "invoice"],
    ),
    (
        "invite-access", "账户与团队权限", "§ 1.4 成员邀请",
        "团队管理员可重新发送邀请，收件人需使用邀请所指向的邮箱。仍无法加入时，记录角色及报错后交由账户管理员检查。",
        ["账号", "账户", "邀请", "成员", "管理员", "权限", "invite"],
    ),
    (
        "plan-comparison", "套餐能力与权益", "§ 2.3 Team 套餐",
        "Team 套餐提供多人协作及团队共享空间。当前账期内套餐能力按生效订阅保留，成员权限继续由团队管理员管理。",
        ["套餐", "team", "协作", "权益", "共享"],
    ),
    (
        "sign-in-recovery", "登录问题排查", "§ 1.2 验证邮件",
        "确认登录邮箱，检查垃圾邮件及企业邮箱过滤规则，再从登录页重新发送验证码。账户受限时由人工复核。",
        ["登录", "验证", "验证码", "收不到", "邮件", "login"],
    ),
]

CUSTOMERS = [
    ("林遥", "远山设计", "lin.yao", "Team", "active", 12900, "paid"),
    ("陈序", "墨迹工具", "chen.xu", "Pro", "active", 6900, "paid"),
    ("许荞", "山雀工作室", "xu.qiao", "Team", "active", 12900, "paid"),
    ("周定", "白桥互联", "zhou.ding", "Starter", "active", 2900, "failed"),
    ("黎悦", "方形软件", "li.yue", "Pro", "restricted", 6900, "paid"),
    ("宋栩", "鲸鱼协作", "song.xu", "Starter", "active", 2900, "pending"),
]

CASES = [
    (0, "暂停下一期自动续费", "请帮我关闭自动续费。Team 套餐本期已经支付，当前订阅到期前还能继续使用吗？", "high"),
    (1, "发票与订单金额核对", "我想确认本月账单和订单是否匹配，最近扣款多少钱？", "normal"),
    (2, "团队成员收不到邀请", "邀请已经发出，新成员登录后仍未看到团队空间。", "normal"),
    (3, "订单支付失败后的状态确认", "支付失败后还会重新扣款吗？请查一下最近的订单。", "low"),
    (4, "账号受限与验证码异常", "账号受限，换浏览器也收不到登录验证码，请协助核对。", "high"),
    (5, "查询升级套餐权益", "我想了解 Team 套餐的多人协作和共享能力。", "low"),
]


def _staff(db: Session, workspace: Workspace, name: str, email: str, role: str, password_hash: str) -> Staff:
    staff = Staff(workspace_id=workspace.id, name=name, email=email, role=role, password_hash=password_hash)
    db.add(staff)
    return staff


def _workspace(db: Session, name: str, slug: str) -> Workspace:
    workspace = Workspace(name=name, slug=slug)
    db.add(workspace)
    db.flush()
    return workspace


def install(db: Session) -> bool:
    if db.scalar(select(Workspace.id).where(Workspace.slug == "beichen")) is not None:
        return False
    password_hash = hash_password(DEMO_PASSWORD)
    workspace = _workspace(db, "北辰科技", "beichen")
    other_workspace = _workspace(db, "轨道软件", "orbital")
    agent = _staff(db, workspace, "许青", "agent@servicepilot.demo", "agent", password_hash)
    _staff(db, workspace, "沈宁", "reviewer@servicepilot.demo", "reviewer", password_hash)
    other_reviewer = _staff(db, other_workspace, "梁枫", "reviewer@orbital.demo", "reviewer", password_hash)
    db.add_all(
        Document(workspace_id=workspace.id, slug=slug, title=title, section=section, excerpt=excerpt, keywords=keywords)
        for slug, title, section, excerpt, keywords in DOCUMENTS
    )

    customers = []
    now = utcnow()
    for index, (name, company, email, plan, status, amount, order_status) in enumerate(CUSTOMERS, 1):
        customer = Customer(workspace_id=workspace.id, name=name, company=company,
                            email=f"{email}@customer.demo", plan=plan, status=status)
        db.add(customer)
        db.flush()
        db.add(Subscription(
            customer_id=customer.id, plan=plan, status="active", auto_renew=index != 4,
            renews_at=now + timedelta(days=5 + index),
        ))
        db.add(Order(
            customer_id=customer.id, code=f"ORD-26012{index:02d}", amount_cents=amount,
            currency="CNY", status=order_status, created_at=now - timedelta(days=index + 2),
        ))
        customers.append(customer)

    other_customer = Customer(
        workspace_id=other_workspace.id, name="游晴", company="测试空间", email="you.qing@customer.demo",
        plan="Starter", status="active",
    )
    db.add(other_customer)
    db.flush()
    create_ticket(db, other_reviewer, TicketInput(customer_id=other_customer.id, title="外部工作区测试工单", body="测试团队工作区边界。"))

    seeded_cases = []
    for customer_index, title, body, priority in CASES:
        ticket = create_ticket(db, agent, TicketInput(
            customer_id=customers[customer_index].id, title=title, body=body, priority=priority,
        ))
        seeded_cases.append(ticket)

    history = seeded_cases[3]
    execute_run(db, agent, history["id"], history["messages"][0]["body"], "seed-billing", include_operator=False, allow_model=False)
    transition_ticket(db, agent, history["id"], "resolved")
    transition_ticket(db, agent, seeded_cases[4]["id"], "needs_human")
    first = seeded_cases[0]
    execute_run(db, agent, first["id"], first["messages"][0]["body"], "seed-renewal", include_operator=False, allow_model=False)
    return True


def main():
    if os.getenv("PILOT_SECURE_COOKIE", "").lower() in {"1", "true"}:
        raise SystemExit("Demo fixtures are disabled when secure deployment cookies are enabled.")
    with engine.begin() as connection, Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False,
    ) as db:
        seeded = install(db)
        db.commit()
    print("Synthetic ServicePilot workspaces installed." if seeded else "Synthetic workspaces already exist.")


if __name__ == "__main__":
    main()
