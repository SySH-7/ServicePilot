"""FastAPI integration contracts backed by an isolated, real MySQL database."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Barrier, Thread
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

database = os.getenv("DATABASE_URL")
if not database:
    pytest.exit("Set DATABASE_URL to an isolated ServicePilot MySQL test database.")
url = make_url(database)
if url.get_backend_name() != "mysql" or not (url.database or "").endswith("_test"):
    pytest.exit("These tests require a MySQL database whose name ends in _test.")

from servicepilot import tickets
from servicepilot.auth import COOKIE_NAME, hash_password, token_digest
from servicepilot.db import SessionLocal, utcnow
from servicepilot.main import make_legacy_test_app
from servicepilot.models import Approval, AuditEvent, Customer, LoginSession, Run, Staff, Subscription, Workspace

app = make_legacy_test_app()

PASSWORD = "PilotDemo!2026"
REVIEWER = "reviewer@servicepilot.demo"
AGENT = "agent@servicepilot.demo"
QUESTION = "请核查订单和订阅。请帮我暂停自动续费。"


def login(client, email=REVIEWER, password=PASSWORD):
    response = client.post("/api/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response


@pytest.fixture
def reviewer():
    with TestClient(app, raise_server_exceptions=False) as client:
        login(client)
        yield client


@pytest.fixture
def agent():
    with TestClient(app, raise_server_exceptions=False) as client:
        login(client, AGENT)
        yield client


@pytest.fixture
def customer():
    unique = uuid4().hex
    with SessionLocal.begin() as db:
        staff = db.scalar(select(Staff).where(Staff.email == REVIEWER))
        item = Customer(
            workspace_id=staff.workspace_id, name="验收账号", company="合成测试",
            email=f"customer-{unique}@example.test", plan="Pro", status="active",
        )
        db.add(item)
        db.flush()
        subscription = Subscription(
            customer_id=item.id, plan="Pro", status="active", auto_renew=True,
            renews_at=utcnow() + timedelta(days=7), version=1,
        )
        db.add(subscription)
        db.flush()
        return item.id, subscription.id


def new_ticket(client, customer_id):
    response = client.post("/api/tickets", json={
        "customer_id": customer_id, "title": "验收 · 暂停续费",
        "body": "我需要客服帮忙核对续费。", "priority": "high",
    })
    assert response.status_code in {200, 201}, response.text
    return response.json()["id"]


def details(client, ticket_id):
    response = client.get(f"/api/tickets/{ticket_id}")
    assert response.status_code == 200, response.text
    return response.json()


def execute(client, ticket_id, *, question=QUESTION, key=None):
    return client.post(
        f"/api/tickets/{ticket_id}/runs",
        json={"question": question}, headers={"Idempotency-Key": key or uuid4().hex},
    )


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    result = []
    for block in response.text.strip().split("\n\n"):
        lines = block.splitlines()
        event = next(line[6:].strip() for line in lines if line.startswith("event:"))
        data = "\n".join(line[5:].strip() for line in lines if line.startswith("data:"))
        result.append((event, json.loads(data)))
    return result


def propose(client, customer_id):
    ticket_id = new_ticket(client, customer_id)
    stream = events(execute(client, ticket_id))
    assert stream[-1][0] == "completed"
    ticket = details(client, ticket_id)
    assert ticket["status"] == "pending_approval", ticket
    assert ticket["subscription"]["auto_renew"] is True
    return ticket_id, ticket["approvals"][-1]["id"]


def decide(client, approval_id, decision="approve", reason="验收已核对请求和证据"):
    return client.post(
        f"/api/approvals/{approval_id}/decision", json={"decision": decision, "reason": reason},
    )


def test_health_is_backed_by_mysql():
    from servicepilot.db import engine
    from sqlalchemy import text

    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
    with engine.connect() as conn:
        assert engine.dialect.name == "mysql"
        assert conn.scalar(text("SELECT VERSION()")).startswith("8.")


def test_login_revoke_and_expiry():
    with TestClient(app) as client:
        assert client.get("/api/tickets").status_code == 401
        rejected = client.post("/api/login", json={"email": REVIEWER, "password": "wrong"})
        assert rejected.status_code == 401
        result = login(client)
        cookie = result.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie
        assert client.get("/api/me").json()["role"] == "reviewer"
        token = client.cookies.get(COOKIE_NAME)
        assert client.post("/api/logout").status_code in {200, 204}
        with SessionLocal() as db:
            assert db.get(LoginSession, token_digest(token)) is None
        assert client.get("/api/me").status_code == 401
        login(client)
        token = client.cookies.get(COOKIE_NAME)
        with SessionLocal.begin() as db:
            db.get(LoginSession, token_digest(token)).expires_at = utcnow() - timedelta(seconds=1)
        assert client.get("/api/me").status_code == 401


def test_tenant_boundary_includes_customer_selection_and_writes(reviewer):
    unique = uuid4().hex
    with SessionLocal.begin() as db:
        workspace = Workspace(name="独立验收工作区", slug=f"test-{unique}")
        db.add(workspace)
        db.flush()
        staff_email = f"reviewer-{unique}@example.test"
        db.add(Staff(
            workspace_id=workspace.id, email=staff_email, name="隔离验证",
            role="reviewer", password_hash=hash_password(PASSWORD),
        ))
        customer = Customer(
            workspace_id=workspace.id, email=f"tenant-{unique}@example.test",
            name="隔离客户", company="测试组织", plan="Pro", status="active",
        )
        db.add(customer)
        db.flush()
        customer_id = customer.id
    with TestClient(app) as other:
        login(other, staff_email)
        ticket_id = new_ticket(other, customer_id)
        assert details(other, ticket_id)["customer"]["id"] == customer_id
        assert reviewer.get(f"/api/tickets/{ticket_id}").status_code == 404
        assert reviewer.post(
            f"/api/tickets/{ticket_id}/transition", json={"status": "resolved"},
        ).status_code == 404
        assert execute(reviewer, ticket_id).status_code == 404
        blocked = reviewer.post("/api/tickets", json={
            "customer_id": customer_id, "title": "无权访问的客户", "body": "验收用样例",
        })
        assert blocked.status_code == 404


def test_sse_and_durable_idempotent_run(reviewer, customer):
    ticket_id = new_ticket(reviewer, customer[0])
    key = uuid4().hex
    stream = events(execute(reviewer, ticket_id, key=key))
    assert stream[0][0] == "run_started"
    tools = [body for event, body in stream if event == "tool"]
    assert len(tools) >= 3
    assert all(tool["status"] == "succeeded" for tool in tools)
    assert stream[-1][0] == "completed"
    stored = details(reviewer, ticket_id)
    run = stored["runs"][0]
    assert run["evidence"]
    assert run["answer"] == "".join(data["text"] for event, data in stream if event == "delta")
    replay = events(execute(reviewer, ticket_id, key=key))
    assert replay[-1][1]["run_id"] == run["id"]
    assert len(details(reviewer, ticket_id)["runs"]) == 1
    assert execute(reviewer, ticket_id, key=key, question="换一个问题").status_code == 409


def test_approval_scope_role_and_transition(reviewer, agent, customer):
    ticket_id, approval_id = propose(agent, customer[0])
    assert decide(agent, approval_id).status_code == 403
    manual_close = agent.post(f"/api/tickets/{ticket_id}/transition", json={"status": "resolved"})
    assert manual_close.status_code == 409
    response = decide(reviewer, approval_id)
    assert response.status_code == 200, response.text
    ticket = details(reviewer, ticket_id)
    assert ticket["status"] == "resolved"
    assert ticket["subscription"]["auto_renew"] is False
    assert ticket["approvals"][-1]["status"] == "approved"
    assert sum(row["event"] == "approval.approved" for row in ticket["audit"]) == 1


def test_rejection_has_no_business_write(reviewer, customer):
    ticket_id, approval_id = propose(reviewer, customer[0])
    response = decide(reviewer, approval_id, "reject", "需要联系客户再次确认")
    assert response.status_code == 200, response.text
    ticket = details(reviewer, ticket_id)
    assert ticket["approvals"][-1]["status"] == "rejected"
    assert ticket["status"] == "needs_human"
    assert ticket["subscription"]["auto_renew"] is True


def concurrent_decisions(approval_ids):
    barrier = Barrier(len(approval_ids))

    def worker(approval_id):
        with TestClient(app, raise_server_exceptions=False) as client:
            login(client)
            barrier.wait(timeout=12)
            response = decide(client, approval_id)
            return response.status_code, response.text

    with ThreadPoolExecutor(max_workers=len(approval_ids)) as pool:
        return list(pool.map(worker, approval_ids))


def test_concurrent_retry_updates_subscription_once(reviewer, customer):
    ticket_id, approval_id = propose(reviewer, customer[0])
    results = concurrent_decisions([approval_id, approval_id, approval_id])
    assert [code for code, _ in results] == [200, 200, 200], results
    with SessionLocal() as db:
        assert db.get(Subscription, customer[1]).version == 2
        assert db.scalar(
            select(func.count()).select_from(AuditEvent)
            .where(AuditEvent.ticket_id == ticket_id, AuditEvent.event == "approval.approved")
        ) == 1
    assert decide(reviewer, approval_id, "reject").status_code == 409


def test_competing_tickets_prevent_stale_business_write(reviewer, customer):
    first = propose(reviewer, customer[0])
    second = propose(reviewer, customer[0])
    results = concurrent_decisions([first[1], second[1]])
    assert all(code in {200, 409} for code, _ in results), results
    with SessionLocal() as db:
        states = {db.get(Approval, first[1]).status, db.get(Approval, second[1]).status}
        assert states == {"approved", "stale"}
        assert db.get(Subscription, customer[1]).version == 2


def test_approval_failure_rolls_back_existing_database_changes(reviewer, customer, monkeypatch):
    ticket_id, approval_id = propose(reviewer, customer[0])
    real_record_audit = tickets.record_audit

    def unavailable(db, ticket, actor_id, event, details):
        if event == "approval.approved":
            db.flush()
            raise RuntimeError("Injected failure after business write, before audit")
        return real_record_audit(db, ticket, actor_id, event, details)

    with monkeypatch.context() as scoped:
        scoped.setattr(tickets, "record_audit", unavailable)
        assert decide(reviewer, approval_id).status_code == 500
    with SessionLocal() as db:
        assert db.get(Approval, approval_id).status == "pending"
        assert db.get(Subscription, customer[1]).version == 1
        assert db.get(Subscription, customer[1]).auto_renew is True
        assert db.scalar(
            select(func.count()).select_from(AuditEvent)
            .where(AuditEvent.ticket_id == ticket_id, AuditEvent.event == "approval.approved")
        ) == 0
    assert decide(reviewer, approval_id).status_code == 200


def test_input_errors_and_unknown_question_do_not_create_approval(reviewer, customer):
    ticket_id = new_ticket(reviewer, customer[0])
    assert execute(reviewer, ticket_id, question=" ").status_code == 422
    assert reviewer.post(
        f"/api/tickets/{ticket_id}/transition", json={"status": "invalid"},
    ).status_code == 422
    stream = events(execute(reviewer, ticket_id, question="请介绍一下欧罗巴冰盖。"))
    assert stream[-1][0] == "completed"
    record = details(reviewer, ticket_id)
    assert not record["approvals"]
    assert record["subscription"]["auto_renew"] is True
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Run).where(Run.ticket_id == ticket_id)) == 1


def test_informational_question_cannot_propose_pause(reviewer, customer):
    ticket_id = new_ticket(reviewer, customer[0])
    stream = events(execute(reviewer, ticket_id, question="请问如何暂停自动续费？"))
    assert stream[-1][0] == "completed"
    record = details(reviewer, ticket_id)
    assert record["runs"][-1]["evidence"]
    assert record["approvals"] == []
    assert record["subscription"]["auto_renew"] is True


def test_compatible_model_classifier_and_invalid_output_fallback(reviewer, customer, monkeypatch):
    received = []

    class Classifier(BaseHTTPRequestHandler):
        def do_POST(self):
            packet = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, packet))
            intent = "billing" if len(received) == 1 else "edit_subscription"
            payload = json.dumps({"choices": [{"message": {"content": intent}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Classifier) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            monkeypatch.setenv("PILOT_MODEL_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
            monkeypatch.setenv("PILOT_MODEL_NAME", "integration-classifier")
            monkeypatch.delenv("PILOT_MODEL_API_KEY", raising=False)
            ticket_id = new_ticket(reviewer, customer[0])
            events(execute(reviewer, ticket_id, question="请核对这笔订单"))
            events(execute(reviewer, ticket_id, question="请核对另一笔订单"))
        finally:
            server.shutdown()
            thread.join(timeout=5)

    assert [path for path, _ in received] == ["/v1/chat/completions"] * 2
    assert received[0][1]["messages"][-1]["content"] == "请核对这笔订单"
    result = details(reviewer, ticket_id)
    assert [run["mode"] for run in result["runs"]] == ["model", "rules"]
    assert result["runs"][0]["steps"][0]["output"] == {"intent": "billing"}
    assert result["runs"][1]["steps"][0]["status"] == "failed"
    assert result["approvals"] == []


def test_concurrent_ticket_numbers_are_unique(reviewer, customer):
    barrier = Barrier(3)

    def worker(_):
        with TestClient(app) as client:
            login(client)
            barrier.wait(timeout=12)
            return new_ticket(client, customer[0])

    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(worker, range(3)))
    assert len(set(ids)) == 3
    codes = {details(reviewer, ticket_id)["code"] for ticket_id in ids}
    assert len(codes) == 3


def test_concurrent_run_retry_replays_single_tool_trace(reviewer, customer):
    ticket_id = new_ticket(reviewer, customer[0])
    key = uuid4().hex
    barrier = Barrier(3)

    def worker(_):
        with TestClient(app) as client:
            login(client)
            barrier.wait(timeout=12)
            return events(execute(client, ticket_id, key=key))[-1][1]["run_id"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        run_ids = list(pool.map(worker, range(3)))

    assert len(set(run_ids)) == 1
    result = details(reviewer, ticket_id)
    assert len(result["runs"]) == 1
    assert len(result["approvals"]) == 1
    assert len(result["messages"]) == 3


def test_read_tool_failure_is_a_durable_handoff(reviewer, customer, monkeypatch):
    from servicepilot import agent

    def unavailable(*_):
        raise RuntimeError("Injected knowledge lookup failure")

    monkeypatch.setattr(agent, "search_knowledge", unavailable)
    ticket_id = new_ticket(reviewer, customer[0])
    stream = events(execute(reviewer, ticket_id))
    assert stream[-1][1]["status"] == "failed"
    result = details(reviewer, ticket_id)
    assert result["status"] == "needs_human"
    assert result["approvals"] == []
    assert result["runs"][0]["steps"][0]["status"] == "failed"
    assert result["subscription"]["auto_renew"] is True
