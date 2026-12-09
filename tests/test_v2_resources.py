"""API integration checks for V2 tenant resources on a configured MySQL test schema."""
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from servicepilot.db import SessionLocal
from servicepilot.knowledge import search_knowledge
from servicepilot.main import app


PASSWORD = "PilotDemo!2026"

url = make_url(os.environ.get("DATABASE_URL", ""))
if url.get_backend_name() != "mysql" or not (url.database or "").endswith("_test"):
    pytest.exit("Set DATABASE_URL to a dedicated MySQL test database.")


def login(client, email="reviewer@servicepilot.demo", password=PASSWORD):
    response = client.post("/api/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def reviewer():
    client = TestClient(app)
    login(client)
    return client


def test_old_mutations_unavailable_and_validation_redacts_secret(reviewer):
    for path in ("/api/tickets", "/api/tickets/1/runs", "/api/tickets/1/transition", "/api/approvals/1/decision"):
        assert reviewer.post(path, json={}).status_code in (404, 405)
    invalid = "sensitive-placeholder-" * 50
    response = reviewer.post("/api/v2/admin/members", json={
        "name": "客服测试", "email": "validation@example.test", "password": invalid,
    })
    assert response.status_code == 422
    assert invalid not in response.text and '"input"' not in response.text


def test_knowledge_versions_retrieval_and_isolation(reviewer):
    title = f"极光渠道 {uuid4().hex[:8]}"
    draft = reviewer.post("/api/v2/knowledge", json={
        "title": title, "category": "授权策略", "tags": ["极光渠道", "企业认证"],
        "body": "极光渠道\n企业认证正常后可以申请设备授权。请先检查管理员权限。",
    })
    assert draft.status_code == 201, draft.text
    first = draft.json()
    article_id = first["id"]
    path = f"/api/v2/knowledge/{article_id}"
    workspace_id = reviewer.get("/api/me").json()["workspace_id"]
    with SessionLocal() as db:
        assert not any(row["document_id"] == article_id for row in search_knowledge(db, workspace_id, "极光渠道 企业认证"))
    assert reviewer.post(f"{path}/status", json={"status": "published"}).status_code == 200
    with SessionLocal() as db:
        evidence = next(row for row in search_knowledge(db, workspace_id, "极光渠道 管理员权限") if row["document_id"] == article_id)
    assert evidence["revision"] == 1 and "管理员权限" in evidence["excerpt"]
    assert evidence["end"] - evidence["start"] == len(evidence["excerpt"])

    changed = reviewer.put(path, json={
        "title": title, "category": "授权策略", "tags": ["极光渠道"],
        "body": "极光渠道\n第二版要求由企业所有者审批。", "expected_revision": 1,
    })
    assert changed.status_code == 200, changed.text
    assert changed.json()["published_revision"] == 1
    assert reviewer.put(path, json={"title": title, "body": "过期修改不会覆盖", "expected_revision": 1}).status_code == 409
    retained = reviewer.get(path).json()["versions"]
    assert [row["revision"] for row in retained] == [2, 1]
    assert "管理员权限" in retained[1]["body"]
    assert reviewer.post(f"{path}/status", json={"status": "archived"}).status_code == 200
    with SessionLocal() as db:
        assert not any(row["document_id"] == article_id for row in search_knowledge(db, workspace_id, "极光渠道 企业认证"))

    agent = TestClient(app)
    login(agent, "agent@servicepilot.demo")
    assert agent.put(path, json={"title": title, "body": "客服账号没有编辑权限"}).status_code == 403
    other = TestClient(app)
    login(other, "reviewer@orbital.demo")
    assert other.get(path).status_code == 404
    assert other.get("/api/v2/knowledge", params={"q": title}).json()["total"] == 0


def test_fresh_workspace_business_provisioning_and_account_scope(reviewer):
    unique = uuid4().hex[:12]
    email = f"owner-{unique}@example.test"
    new = reviewer.post("/api/v2/admin/workspaces", json={
        "name": "新测试工作区", "slug": f"test-{unique}", "admin_email": email, "admin_password": PASSWORD,
    })
    assert new.status_code == 201, new.text
    owner = TestClient(app)
    login(owner, email)
    assert owner.get("/api/v2/tickets").json()["total"] == 0
    assert owner.get("/api/v2/knowledge").json()["total"] == 0
    assert owner.get("/api/v2/admin/workspace").json()["slug"] == f"test-{unique}"
    staff = owner.post("/api/v2/admin/members", json={
        "name": "新客服", "email": f"agent-{unique}@example.test", "password": PASSWORD, "role": "agent",
    })
    assert staff.status_code == 201, staff.text
    created = owner.post("/api/v2/business/customers", json={
        "name": "测试客户", "email": f"customer-{unique}@example.test", "company": "合成机构",
        "plan": "Team", "portal_password": PASSWORD,
    })
    assert created.status_code == 201, created.text
    path = "/api/v2/business/customers/" + str(created.json()["id"])
    assert reviewer.get(path).status_code == 404
    assert owner.get(path).json()["orders"] == []
    order_payload = {"code": f"ORD-{unique}", "amount_cents": 4900}
    assert owner.post(f"{path}/orders", json=order_payload).status_code == 201
    assert owner.post(f"{path}/orders", json=order_payload).status_code == 409
    assert owner.put(f"{path}/subscription", json={"plan": "Team", "auto_renew": True}).status_code == 201
    assert owner.put(f"{path}/subscription", json={"plan": "Team", "auto_renew": False}).status_code == 409
    assert owner.get(path).json()["subscription"]["auto_renew"] is True
    needle = owner.get("/api/v2/admin/audit", params={"q": "synthetic_order"}).json()
    assert needle["total"] == 1
    assert needle["items"][0]["event"] == "synthetic_order.created"
    summary = owner.get("/api/v2/admin/overview").json()
    assert summary["tickets"] == 0
    assert summary["runs"]["input_tokens"] is None
    assert summary["runs"]["success_rate"] is None


def test_reserved_manager_identity_requires_deployment_provisioning(reviewer, monkeypatch):
    unique = uuid4().hex[:10]
    email = f"Reserved-{unique}@example.test"
    monkeypatch.setenv("PILOT_MODEL_ADMIN_EMAILS", email.upper())
    assert reviewer.post("/api/v2/admin/members", json={
        "name": "普通主管要求配置新账号", "email": email, "password": PASSWORD, "role": "reviewer",
    }).status_code == 403
    assert reviewer.post("/api/v2/admin/workspaces", json={
        "name": "隔离资料", "slug": f"test-{unique}", "admin_email": email, "admin_password": PASSWORD,
    }).status_code == 403
