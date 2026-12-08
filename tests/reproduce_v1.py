"""Run against the immutable 22b96c8 code and a disposable MySQL *_v1_repro_test."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

url = make_url(os.environ["DATABASE_URL"])
assert url.get_backend_name() == "mysql" and (url.database or "").endswith("_v1_repro_test")

from servicepilot.db import SessionLocal
from servicepilot.main import app
from servicepilot.models import Approval, Run, Staff, Ticket, Workspace

with TestClient(app) as client:
    login = client.post("/api/login", json={
        "email": "reviewer@servicepilot.demo", "password": "PilotDemo!2026",
    })
    login.raise_for_status()
    customer = client.get("/api/customers").json()[0]["id"]

    def intake(title, body="本次需要处理客户问题"):
        response = client.post("/api/tickets", json={"customer_id": customer, "title": title, "body": body})
        response.raise_for_status()
        return response.json()["id"]

    def run(ticket, question):
        response = client.post(f"/api/tickets/{ticket}/runs", json={"question": question},
                               headers={"Idempotency-Key": uuid4().hex})
        response.raise_for_status()
        return response

    def get(ticket):
        return client.get(f"/api/tickets/{ticket}").json()

    billing = intake("重复扣款")
    run(billing, "被重复扣费了两次，要求退钱")
    record = get(billing)
    tools = [step["tool"] for step in record["runs"][-1]["steps"]]
    print(f"01 duplicate-charge sorting: tools={tools}, ticket={record['status']}, "
          f"answer={record['runs'][-1]['answer'].splitlines()[0]}")
    assert "get_order" not in tools

    for question in ("把自动续费关掉", "我不想再续费了"):
        ticket = intake("口语表达")
        run(ticket, question)
        proposals = len(get(ticket)["approvals"])
        print(f"02 natural request {question!r}: proposals={proposals}")
        assert proposals == 0

    ticket = intake("同一审批员发起和批准")
    run(ticket, "请帮我关闭自动续费")
    decision = client.post(f"/api/approvals/{get(ticket)['approvals'][0]['id']}/decision",
                           json={"decision": "approve", "reason": "复现自审"})
    print(f"03 maker-checker: decision HTTP {decision.status_code}")
    assert decision.status_code == 200

    ticket = intake("未答复的结单")
    assert [m["role"] for m in get(ticket)["messages"]] == ["customer"]
    close = client.post(f"/api/tickets/{ticket}/transition", json={"status": "resolved"})
    print(f"04 close without reply: HTTP {close.status_code}")
    assert close.status_code == 200

    pending = next(row["id"] for row in client.get("/api/tickets").json() if row["status"] == "pending_approval")
    run(pending, "我改变主意了，保留自动续费")
    wait = get(pending)
    print(f"05 changed mind: ticket={wait['status']}, approval={wait['approvals'][0]['status']}, "
          f"customer route HTTP {client.get('/api/portal/tickets').status_code}")
    assert wait["approvals"][0]["status"] == "pending"

    ticket = intake("多轮", "第一次咨询发票及订单的金额")
    run(ticket, "那后来怎么样了？")
    latest = get(ticket)["runs"][-1]
    print(f"06 context follow-up: tools={[t['tool'] for t in latest['steps']]}, "
          f"evidence={len(latest['evidence'])}")
    assert all(tool["tool"] != "get_order" for tool in latest["steps"])

    entered, release = Event(), Event()

    def classifier(_):
        entered.set()
        assert release.wait(5)
        return "account"

    ticket = intake("运行锁边界")
    with patch("servicepilot.agent.configured_model_intent", classifier):
        with ThreadPoolExecutor() as pool:
            response = pool.submit(run, ticket, "登录账户")
            try:
                assert entered.wait(5)
                with SessionLocal() as db:
                    row_count = db.scalar(select(func.count()).select_from(Run).where(Run.ticket_id == ticket))
                    assert row_count == 0 and not response.done()
                with SessionLocal() as db:
                    try:
                        db.scalar(select(Ticket.id).where(Ticket.id == ticket).with_for_update(nowait=True))
                        raise AssertionError("V1 unexpectedly released the ticket lock")
                    except OperationalError as error:
                        lock_code = error.orig.args[0]
                        assert lock_code == 3572
                print(f"07/08 model blocked: persisted runs={row_count}, response ready={response.done()}, "
                      f"MySQL lock test={lock_code}")
            finally:
                release.set()
            feed = response.result().text
            assert feed.startswith("event: run_started") and "event: completed" in feed

    with SessionLocal.begin() as db:
        staff = db.scalar(select(Staff).where(Staff.id == login.json()["id"]))
        workspace = db.get(Workspace, staff.workspace_id)
        first_number = workspace.next_ticket_number
        records = [Ticket(workspace_id=workspace.id, customer_id=customer, number=first_number + i,
                          title=f"分页复现 {i}") for i in range(206)]
        db.add_all(records)
        workspace.next_ticket_number += len(records)
    batch = client.get("/api/tickets", params={"page": 2, "q": "完全不匹配的搜索"})
    print(f"09 unsupported page/search: HTTP {batch.status_code}, records={len(batch.json())}")
    assert len(batch.json()) == 200
    knowledge = client.post("/api/kb", json={"title": "新增政策"})
    valid_actions = [str(c.sqltext) for c in Approval.__table__.constraints if hasattr(c, "sqltext") and "action" in str(c.sqltext)]
    print(f"10 KB writes HTTP {knowledge.status_code}, operation constraint={valid_actions}")
    assert knowledge.status_code == 405 and valid_actions == ["action = 'pause_renewal'"]
