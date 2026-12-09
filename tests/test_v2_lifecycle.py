"""V2 lifecycle API integration against an isolated real MySQL schema."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from threading import Barrier
from uuid import uuid4

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from servicepilot import operations
from servicepilot.auth import authenticate, hash_password
from servicepilot.db import Db, SessionLocal, utcnow
from servicepilot.lifecycle import router, runtime_context, runtime_publish
from servicepilot.models import (
    AuditEvent, Customer, OperationExecution, Order, Refund, Staff, Subscription, Ticket, Workspace,
)
from servicepilot.schemas import LoginInput


PASSWORD = "Synthetic!Case2231"
app = FastAPI()
app.include_router(router)


@app.post("/api/login")
def login(data: LoginInput, db: Db, response: Response):
    return authenticate(db, data.email, data.password, response)


@pytest.fixture(scope="session", autouse=True)
def isolated_db():
    url = make_url(os.getenv("DATABASE_URL", "mysql:///"))
    assert url.get_backend_name() == "mysql" and (url.database or "").endswith("_test"), "Use an isolated MySQL test database."


@pytest.fixture
def workspace():
    uid = uuid4().hex[:12]
    with SessionLocal.begin() as db:
        ws = Workspace(name=f"验收 {uid}", slug=f"test-{uid}")
        db.add(ws)
        db.flush()
        staff = []
        password = hash_password(PASSWORD)
        for role, nickname in (("agent", "客服陈"), ("reviewer", "审批宋"), ("reviewer", "审批林")):
            person = Staff(workspace_id=ws.id, role=role, name=nickname,
                           email=f"{uuid4().hex[:8]}@example.test", password_hash=password)
            db.add(person)
            staff.append(person)
        db.flush()
        return ws, *staff


def staff_client(staff):
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post("/api/login", json={"email": staff.email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client


def new_customer(workspace):
    client = TestClient(app)
    auth = {"workspace_slug": workspace.slug, "email": f"{uuid4().hex}@example.test",
            "name": "合成客户", "password": PASSWORD}
    response = client.post("/api/portal/register", json=auth)
    assert response.status_code == 201, response.text
    return client, response.json()["id"], auth


def ticket_for(portal, title="我需要客服确认续费"):
    result = portal.post("/api/portal/tickets", json={"title": title, "body": "把自动续费关掉"})
    assert result.status_code == 201, result.text
    return result.json()["id"]


def add_business(customer_id, amount=1000):
    with SessionLocal.begin() as db:
        subscription = Subscription(customer_id=customer_id, plan="Team", status="active", auto_renew=True,
                                    renews_at=utcnow() + timedelta(days=20))
        order = Order(customer_id=customer_id, code=f"ORD-{uuid4().hex[:16]}", amount_cents=amount,
                      currency="CNY", status="paid")
        db.add_all([subscription, order])
        db.flush()
        return subscription.id, order.id


def stage(client, ticket, *, operation="pause_renewal", parameters=None, key=None):
    if key is None:
        key = uuid4().hex
    return client.post(f"/api/v2/tickets/{ticket}/operations", headers={"Idempotency-Key": key},
                       json={"operation": operation, "parameters": parameters or {}, "reason": "客户已核对"})


def desktop_decision(client, proposal, decision="approve"):
    return client.post(f"/api/v2/approvals/{proposal}/decision",
                       json={"decision": decision, "reason": "审批已验收"})


def test_portal_conversation_drafts_reply_and_archive(workspace):
    ws, agent, _, _ = workspace
    portal, customer_id, credentials = new_customer(ws)
    staff = staff_client(agent)
    ticket_id = ticket_for(portal)
    assert portal.get("/api/v2/tickets").status_code == 401
    assert staff.get("/api/portal/tickets").status_code == 401
    assert staff.patch(f"/api/v2/tickets/{ticket_id}", json={"status": "reply_sent"}).status_code == 409
    assert staff.patch(f"/api/v2/tickets/{ticket_id}", json={"status": "archived"}).status_code == 409
    assert portal.post(f"/api/portal/tickets/{ticket_id}/confirm").status_code == 409
    base = f"/api/v2/tickets/{ticket_id}"
    assert staff.post(f"{base}/messages", json={"kind": "note", "body": "内部编号 123"}).status_code == 201
    with SessionLocal.begin() as db:
        context = runtime_context(db, agent.workspace_id, ticket_id)
        assert context["customer_id"] == customer_id
        assert context["messages"] == [{"role": "user", "content": "把自动续费关掉"}]
        draft = runtime_publish(db, agent, ticket_id, context["revision"], body="能确认是下期续费吗？", kind="clarification")
    reply = staff.post(f"{base}/messages", json={"kind": "reply", "draft_id": draft["draft_id"],
                                                "body": "请确认是下期续费吗？"})
    assert reply.status_code == 201, reply.text
    assert reply.json()["status"] == "waiting_customer"
    assert portal.post(f"/api/portal/tickets/{ticket_id}/confirm").status_code == 409
    assert portal.post(f"/api/portal/tickets/{ticket_id}/messages", json={"body": "是的，下期。"}).status_code == 201
    with SessionLocal.begin() as db:
        context = runtime_context(db, agent.workspace_id, ticket_id)
        assert context["revision"] == 3
        assert [item["role"] for item in context["messages"]] == ["user", "assistant", "user"]
    reply = staff.post(f"{base}/messages", json={"kind": "reply", "body": "已核实说明，请确认。"})
    assert reply.json()["status"] == "reply_sent"
    assert portal.post(f"/api/portal/tickets/{ticket_id}/confirm").json()["status"] == "confirmed"
    assert staff.patch(base, json={"status": "archived"}).json()["status"] == "archived"
    assert portal.post("/api/portal/logout").status_code == 204
    assert portal.get("/api/portal/me").status_code == 401
    response = portal.post("/api/portal/login", json={k: v for k, v in credentials.items() if k != "name"})
    assert response.status_code == 200, response.text
    data = portal.get(f"/api/portal/tickets/{ticket_id}").json()
    assert [message["kind"] for message in data["messages"]] == ["customer", "reply", "customer", "reply"]
    assert {"drafts", "approvals", "audit"}.isdisjoint(data)
    assert "内部编号" not in str(data)


def test_change_of_mind_stales_pending_proposal_and_old_runtime(workspace):
    ws, agent, reviewer, _ = workspace
    portal, customer_id, _ = new_customer(ws)
    staff, supervisor = staff_client(agent), staff_client(reviewer)
    subscription_id, _ = add_business(customer_id)
    ticket_id = ticket_for(portal)
    created = stage(staff, ticket_id)
    assert created.status_code == 201, created.text
    assert portal.post(f"/api/portal/tickets/{ticket_id}/messages", json={"body": "我改变主意，请不要关。"}).status_code == 201
    assert desktop_decision(supervisor, created.json()["id"]).status_code == 409
    record = staff.get(f"/api/v2/tickets/{ticket_id}").json()
    assert record["approvals"][0]["status"] == "stale"
    assert record["pending_approval"] is False
    with pytest.raises(Exception, match="运行期间已变更"):
        with SessionLocal.begin() as db:
            runtime_publish(db, agent, ticket_id, 1, body="过时草稿", kind="reply")
    with SessionLocal() as db:
        assert db.get(Subscription, subscription_id).auto_renew is True


def test_maker_checker_refund_partial_and_no_double_execution(workspace):
    ws, agent, reviewer, other = workspace
    portal, customer_id, _ = new_customer(ws)
    stage_client, maker, checker = staff_client(agent), staff_client(reviewer), staff_client(other)
    _, order_id = add_business(customer_id)
    ticket_id = ticket_for(portal)
    args = {"operation": "refund_order", "parameters": {"order_id": order_id, "amount_cents": 600}}
    first = stage(maker, ticket_id, key="refund-1", **args)
    assert first.status_code == 201, first.text
    proposal = first.json()
    assert proposal["risk"] == "high" and proposal["before"]["refundable_cents"] == 1000
    assert stage(maker, ticket_id, key="refund-1", **args).json()["id"] == proposal["id"]
    assert desktop_decision(maker, proposal["id"]).status_code == 403
    assert desktop_decision(stage_client, proposal["id"]).status_code == 403
    decision = desktop_decision(checker, proposal["id"])
    assert decision.status_code == 200, decision.text
    result = decision.json()["execution"]
    assert result["status"] == "succeeded" and result["result"]["refundable_cents"] == 400
    assert desktop_decision(checker, proposal["id"]).json()["execution"]["id"] == result["id"]
    assert stage(maker, ticket_id, **args).status_code == 409
    assert any(msg["kind"] == "notice" for msg in portal.get(f"/api/portal/tickets/{ticket_id}").json()["messages"])
    assert portal.post(f"/api/portal/tickets/{ticket_id}/confirm").status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Refund).where(Refund.order_id == order_id)) == 1


def test_competing_refunds_use_locked_order_version(workspace):
    ws, agent, reviewer, _ = workspace
    portal, customer_id, _ = new_customer(ws)
    staff = staff_client(agent)
    _, order_id = add_business(customer_id)
    args = {"operation": "refund_order", "parameters": {"order_id": order_id, "amount_cents": 750}}
    proposals = []
    for title in ("第一张争议单", "第二张争议单"):
        result = stage(staff, ticket_for(portal, title), **args)
        assert result.status_code == 201, result.text
        proposals.append(result.json()["id"])
    barrier = Barrier(2)

    def run(item):
        client = staff_client(reviewer)
        barrier.wait(timeout=8)
        response = desktop_decision(client, item)
        assert response.status_code == 200, response.text
        return response.json()["status"]

    with ThreadPoolExecutor(2) as workers:
        assert set(workers.map(run, proposals)) == {"approved", "stale"}
    with SessionLocal() as db:
        assert db.scalar(select(func.sum(Refund.amount_cents)).where(Refund.order_id == order_id)) == 750
        assert db.get(Order, order_id).version == 2


def test_failure_rolls_back_operation_notice_decision_and_audit(workspace, monkeypatch):
    ws, agent, reviewer, _ = workspace
    portal, customer_id, _ = new_customer(ws)
    staff, supervisor = staff_client(agent), staff_client(reviewer)
    subscription_id, _ = add_business(customer_id)
    ticket_id = ticket_for(portal)
    proposal = stage(staff, ticket_id).json()["id"]
    audit = operations.record_audit

    def fail(db, ticket, actor, event, details):
        if event == "operation.executed":
            db.flush()
            raise RuntimeError("Injected exception during synthetic business execution")
        audit(db, ticket, actor, event, details)

    with monkeypatch.context() as patch:
        patch.setattr(operations, "record_audit", fail)
        assert desktop_decision(supervisor, proposal).status_code == 500
    with SessionLocal() as db:
        assert db.get(Subscription, subscription_id).auto_renew is True
        assert db.scalar(select(OperationExecution).where(OperationExecution.proposal_id == proposal)) is None
        assert db.scalar(select(AuditEvent).where(AuditEvent.ticket_id == ticket_id, AuditEvent.event == "operation.executed")) is None
    assert not any(msg["kind"] == "notice" for msg in portal.get(f"/api/portal/tickets/{ticket_id}").json()["messages"])
    assert desktop_decision(supervisor, proposal).json()["execution"]["status"] == "succeeded"
    resume = stage(staff, ticket_id, operation="resume_renewal")
    assert resume.status_code == 201, resume.text
    assert desktop_decision(supervisor, resume.json()["id"]).json()["after"]["auto_renew"] is True


def test_tenant_and_customer_cannot_select_another_account_or_order(workspace):
    ws, agent, reviewer, _ = workspace
    portal, _, _ = new_customer(ws)
    peer, outsider_id, _ = new_customer(ws)
    staff = staff_client(agent)
    _, foreign_order_id = add_business(outsider_id)
    target = ticket_for(portal)
    assert peer.get(f"/api/portal/tickets/{target}").status_code == 404
    assert peer.post(f"/api/portal/tickets/{target}/messages", json={"body": "看工单"}).status_code == 404
    result = stage(staff, target, operation="refund_order", parameters={"order_id": foreign_order_id, "amount_cents": 20})
    assert result.status_code == 404
    with SessionLocal.begin() as db:
        different = Workspace(name="其他空间", slug=f"tenant-{uuid4().hex[:10]}")
        db.add(different)
        db.flush()
        foreign = Staff(workspace_id=different.id, email=f"{uuid4().hex}@example.test",
                        name="外部审批人", role="reviewer", password_hash=reviewer.password_hash)
        db.add(foreign)
        db.flush()
    external = staff_client(foreign)
    assert external.get(f"/api/v2/tickets/{target}").status_code == 404
    assert external.get("/api/v2/approvals").json()["total"] == 0
    assert not external.get("/api/v2/tickets").json()["items"]


def test_queries_search_older_than_200_results_and_combined_filters(workspace):
    ws, agent, _, _ = workspace
    portal, customer_id, _ = new_customer(ws)
    staff = staff_client(agent)
    earliest = ticket_for(portal, "独立旧条目百分号%")
    base = f"/api/v2/tickets/{earliest}"
    response = staff.patch(base, json={"status": "waiting_staff", "priority": "high", "labels": ["退款"], "assignee_id": agent.id})
    assert response.status_code == 200, response.text
    with SessionLocal.begin() as db:
        db.add_all(Ticket(workspace_id=ws.id, customer_id=customer_id, number=2000 + i, title=f"新增 #{i}")
                   for i in range(220))
    page = staff.get("/api/v2/tickets", params={"page": 3, "page_size": 7})
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 221 and len(page.json()["items"]) == 7
    found = staff.get("/api/v2/tickets", params={
        "q": "%", "status": "waiting_staff", "priority": "high", "assignee_id": agent.id, "label": "退款",
    })
    assert found.status_code == 200, found.text
    assert [ticket["id"] for ticket in found.json()["items"]] == [earliest]


def test_human_takeover_prevents_stale_draft_after_resume(workspace):
    ws, agent, _, _ = workspace
    portal, _, _ = new_customer(ws)
    staff = staff_client(agent)
    ticket_id = ticket_for(portal)
    root = f"/api/v2/tickets/{ticket_id}"
    assert staff.patch(root, json={"mode": "manual"}).json()["mode"] == "manual"
    assert staff.patch(root, json={"mode": "agent"}).json()["mode"] == "agent"
    with SessionLocal.begin() as db:
        context = runtime_context(db, agent.workspace_id, ticket_id)
        assert context["revision"] == 3
    with pytest.raises(Exception, match="运行期间已变更"):
        with SessionLocal.begin() as db:
            runtime_publish(db, agent, ticket_id, 1, body="人工接管前的答复", kind="reply")


def test_agent_operation_waits_for_staff_review_before_independent_approval(workspace):
    ws, agent, reviewer, _ = workspace
    portal, customer_id, _ = new_customer(ws)
    staff, supervisor = staff_client(agent), staff_client(reviewer)
    _, order_id = add_business(customer_id)
    ticket_id = ticket_for(portal)
    with SessionLocal.begin() as db:
        context = runtime_context(db, ws.id, ticket_id)
        record = runtime_publish(
            db, agent, ticket_id, context["revision"], body="退款还需要审批", kind="reply",
            proposal={"operation": "refund_order", "parameters": {"order_id": order_id, "amount_cents": 500},
                      "reason": "已核对订单"},
            runtime_run_id=int(uuid4().hex[:7], 16),
        )
    approval_id = record["proposal_id"]
    detail = staff.get(f"/api/v2/tickets/{ticket_id}").json()
    assert detail["approvals"][0]["status"] == "draft" and not detail["pending_approval"]
    assert desktop_decision(supervisor, approval_id).status_code == 409
    endpoint = f"/api/v2/approvals/{approval_id}/submit"
    request = {"reason": "客服复核金额", "parameters": {"order_id": order_id, "amount_cents": 400}}
    assert supervisor.post(endpoint, json=request).status_code == 403
    submitted = staff.post(endpoint, json=request)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "pending"
    assert submitted.json()["after"]["refunded_cents"] == 400
    assert staff.post(endpoint, json=request).json()["status"] == "pending"
    approved = desktop_decision(supervisor, approval_id).json()
    assert approved["execution"]["result"]["refunded_cents"] == 400


def test_customer_change_invalidates_unsubmitted_operation_draft(workspace):
    ws, agent, _, _ = workspace
    portal, customer_id, _ = new_customer(ws)
    staff = staff_client(agent)
    add_business(customer_id)
    ticket_id = ticket_for(portal)
    with SessionLocal.begin() as db:
        context = runtime_context(db, ws.id, ticket_id)
        record = runtime_publish(
            db, agent, ticket_id, context["revision"], body="建议暂停", kind="reply",
            proposal={"operation": "pause_renewal", "parameters": {}, "reason": "原始客户要求"},
            runtime_run_id=int(uuid4().hex[:7], 16),
        )
    assert portal.post(f"/api/portal/tickets/{ticket_id}/messages", json={"body": "不用关了，谢谢。"}).status_code == 201
    response = staff.post(f'/api/v2/approvals/{record["proposal_id"]}/submit', json={"reason": "过期的处理依据"})
    assert response.status_code == 409
    detail = staff.get(f"/api/v2/tickets/{ticket_id}").json()
    assert detail["approvals"][0]["status"] == "stale"
    assert detail["drafts"][0]["state"] == "superseded"
