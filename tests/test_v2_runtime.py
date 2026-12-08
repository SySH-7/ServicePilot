"""V2 protocol tests use an authorized loopback fixture, never a paid model endpoint."""

from contextlib import contextmanager
from datetime import timedelta
import json
import os
import socket
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest
import uvicorn
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url

from model_protocol_fixture import CompatibleFixture
from servicepilot.auth import hash_password
from servicepilot.db import SessionLocal, utcnow
from servicepilot.main import app
from servicepilot.model_gateway import GatewayError, OpenAICompatible, endpoint_policy, resolve_endpoint
from servicepilot.models import Order, ReplyDraft, Staff, Subscription, Ticket, Workspace
from servicepilot.runtime_models import ModelConfig, RuntimeRun
from servicepilot.runtime_tools import ToolError, ToolState, checked_arguments, invoke_tool


PASSWORD = "Synthetic!Runtime-2026"
SECRET = "fixture-key-only-7E919"
STAFF_ONLY = "不会发送给付费模型的客服内部备注"


def okay(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def people(monkeypatch):
    url = make_url(os.getenv("DATABASE_URL", "mysql:///"))
    assert url.get_backend_name() == "mysql" and (url.database or "").endswith("_test"), "Use an isolated MySQL test database"
    with SessionLocal.begin() as db:
        unique = uuid4().hex[:12]
        workspace = Workspace(slug=f"runtime-{unique}", name=f"Agent 验收 {unique}")
        db.add(workspace)
        db.flush()
        encrypted = hash_password(PASSWORD)
        staff = Staff(workspace_id=workspace.id, email=f"agent-{unique}@example.test", name="客服",
                      role="agent", password_hash=encrypted)
        owner = Staff(workspace_id=workspace.id, email=f"manager-{unique}@example.test", name="模型管理员",
                      role="reviewer", password_hash=encrypted)
        db.add_all([staff, owner])
        db.flush()
    monkeypatch.setenv("PILOT_MODEL_ADMIN_EMAILS", owner.email)
    monkeypatch.setenv("PILOT_MODEL_MASTER_KEY", Fernet.generate_key().decode("ascii"))
    return workspace, owner, staff


def login(client, staff):
    return okay(client.post("/api/login", json={"email": staff.email, "password": PASSWORD}))


def create_case(portal, workspace, body="账单出现多笔扣款，请查核真实订单。"):
    customer = okay(portal.post("/api/portal/register", json={
        "workspace_slug": workspace.slug, "email": f"{uuid4().hex[:8]}@example.test",
        "name": "合成验收用户", "password": PASSWORD,
    }), 201)
    ticket = okay(portal.post("/api/portal/tickets", json={"title": "检查订单及续费", "body": body}), 201)
    with SessionLocal.begin() as db:
        order = Order(customer_id=customer["id"], code=f"TEST-{uuid4().hex[:12]}", status="paid",
                      amount_cents=2200, currency="CNY")
        db.add(order)
        db.add(Subscription(
            customer_id=customer["id"], plan="Basic", status="active", auto_renew=True,
        ))
        db.flush()
        return ticket, order.id


def knowledge(client):
    article = okay(client.post("/api/v2/knowledge", json={
        "title": "重复扣款与退款", "category": "账单处理", "tags": ["退款"],
        "body": "重复扣款先核对客户近期订单及支付时间。核验订阅后人工审核退款，避免重复退款。",
    }), 201)
    return okay(client.post(f"/api/v2/knowledge/{article['id']}/status", json={"status": "published"}))


def begin(client, ticket, instruction="", key=None):
    return okay(client.post(f"/api/v2/tickets/{ticket['id']}/runs", json={"instruction": instruction}, headers={
        "Idempotency-Key": key or uuid4().hex,
    }), 202)


def poll(client, run_id, timeout=10):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        result = okay(client.get(f"/api/v2/runs/{run_id}"))
        if result["status"] not in {"queued", "running"}:
            return result
        sleep(0.07)
    raise AssertionError(f"run {run_id} did not terminate")


def timeline(client, run_id):
    return okay(client.get(f"/api/v2/runs/{run_id}/timeline"))["items"]


def sse_items(stream):
    cursor = None
    kind = ""
    for line in stream.iter_lines():
        if line.startswith("id:"):
            cursor = int(line[3:].strip())
        elif line.startswith("event:"):
            kind = line[6:].strip()
        elif line.startswith("data:"):
            yield cursor, kind, json.loads(line[5:].strip())


@contextmanager
def provider_server(monkeypatch, dispatch):
    with CompatibleFixture(dispatch) as provider:
        thread = Thread(target=provider.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{provider.server_port}/v1"
        monkeypatch.setenv("PILOT_LOCAL_MODEL_BASE_URLS", url)
        try:
            yield provider, url
        finally:
            provider.shutdown()
            thread.join(timeout=3)


@contextmanager
def actual_web_server():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 6
        while not server.started and monotonic() < deadline:
            sleep(0.03)
        assert server.started
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()


def enable_model(client, endpoint, **settings):
    payload = {
        "name": "本机协议夹具", "provider": "openai_compatible", "base_url": endpoint, "model": "fixture-model",
        "api_key": SECRET, "temperature": 0.2, "max_tokens": 256, "timeout_seconds": 8,
        "fallback_rules": False, "token_budget": 16000,
        **settings,
    }
    record = okay(client.post("/api/v2/models", json=payload), 201)
    assert record["has_key"] and SECRET not in json.dumps(record)
    probe = okay(client.post(f"/api/v2/models/{record['id']}/test"))
    assert probe["tool_calling_verified"], probe
    assert okay(client.post(f"/api/v2/models/{record['id']}/activate"))["enabled"]
    return record


def test_runtime_pinned_destination_policy(monkeypatch):
    monkeypatch.delenv("PILOT_LOCAL_MODEL_BASE_URLS", raising=False)
    with pytest.raises(GatewayError, match="允许访问"):
        endpoint_policy("https://127.0.0.1/v1")
    with pytest.raises(GatewayError, match="授权的本地地址"):
        endpoint_policy("http://example.com/v1")
    authorized = "http://127.0.0.1:8008/v1"
    monkeypatch.setenv("PILOT_LOCAL_MODEL_BASE_URLS", authorized)
    assert endpoint_policy(authorized).scope == "local"
    public = endpoint_policy("https://example.com/team/v1")
    assert public.request_path == "/team/v1/chat/completions"
    private_answer = socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.5", 443)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_: [private_answer])
    with pytest.raises(GatewayError, match="允许访问"):
        resolve_endpoint(public, timeout=2)


def test_runtime_tool_rejects_external_customer_argument():
    with pytest.raises(ToolError, match="参数无效"):
        checked_arguments("list_orders", '{"customer_id":42}', "agent")
    with pytest.raises(ToolError, match="未授权"):
        checked_arguments("update_order", "{}", "agent")
    with pytest.raises(ToolError, match="参数无效"):
        checked_arguments("propose_operation", '{"operation":"refund_order","reason":"需要复核","order_id":1}', "agent")


def test_runtime_model_manager_and_encrypted_keys(people, monkeypatch):
    _workspace, owner, employee = people
    endpoint = "http://127.0.0.1:8189/v1"
    monkeypatch.setenv("PILOT_LOCAL_MODEL_BASE_URLS", endpoint)
    with TestClient(app) as manager, TestClient(app) as agent:
        assert login(manager, owner)["can_manage_models"] is True
        assert login(agent, employee)["can_manage_models"] is False
        minimal = {"name": "凭据边界", "base_url": endpoint, "model": "fixture", "api_key": SECRET}
        assert agent.post("/api/v2/models", json=minimal).status_code == 403
        assert okay(agent.get("/api/v2/models")) == {"can_manage": False, "items": []}
        assert manager.post("/api/v2/models", json=minimal, headers={"Origin": "https://other.example"}).status_code == 403
        invalid = manager.post("/api/v2/models", json={**minimal, "temperature": 900})
        assert invalid.status_code == 422 and SECRET not in invalid.text
        row = okay(manager.post("/api/v2/models", json=minimal), 201)
        assert row["has_key"] and SECRET not in json.dumps(row)
        assert manager.post(f"/api/v2/models/{row['id']}/activate").status_code == 409
        with SessionLocal() as db:
            cipher = db.get(ModelConfig, row["id"]).encrypted_key
            assert cipher and SECRET not in cipher
        changed = okay(manager.put(f"/api/v2/models/{row['id']}", json={
            "name": "凭据边界", "base_url": "https://example.com/v1", "model": "fixture",
        }))
        assert not changed["has_key"]
        assert SECRET not in manager.get("/api/v2/models").text


def test_runtime_live_stream_and_unlocked_model_wait(people, monkeypatch):
    workspace, owner, employee = people
    reached_second = Event()
    allow_finish = Event()

    def dispatch(handler, request):
        tools = [message for message in request["messages"] if message["role"] == "tool"]
        handler.stream_response()
        if not tools:
            handler.delta({"reasoning_content": "仅存在于协议夹具的内部字段"})
            handler.call(0, "order-run", "list_orders", {"limit": 3})
            handler.call(1, "know-run", "search_knowledge", {"query": "重复扣款 退款"})
            handler.finish_response("tool_calls")
            return
        references = [
            match["citation"] for message in tools for match in json.loads(message["content"]).get("matches", [])
        ]
        assert references
        handler.delta({"content": "我已核对"})
        reached_second.set()
        assert allow_finish.wait(8), "fixture was not released"
        handler.delta({"content": f"订单与扣费记录。 [{references[0]}]"})
        handler.finish_response()

    with provider_server(monkeypatch, dispatch) as (provider, endpoint), actual_web_server() as url:
        try:
            with httpx.Client(base_url=url, trust_env=False) as manager, httpx.Client(base_url=url, trust_env=False) as staff, httpx.Client(base_url=url, trust_env=False) as portal:
                login(manager, owner)
                login(staff, employee)
                enable_model(manager, endpoint)
                knowledge(manager)
                ticket, order_id = create_case(portal, workspace)
                okay(portal.post(f"/api/portal/tickets/{ticket['id']}/messages", json={"body": "这是补充信息，支付时间是今天上午。"}), 201)
                okay(staff.post(f"/api/v2/tickets/{ticket['id']}/messages", json={"body": STAFF_ONLY, "kind": "note"}), 201)
                key = uuid4().hex
                run_id = begin(staff, ticket, key=key)["id"]
                assert begin(staff, ticket, key=key)["id"] == run_id
                with staff.stream("GET", f"/api/v2/runs/{run_id}/events") as response:
                    assert response.status_code == 200
                    for cursor, kind, payload in sse_items(response):
                        if kind == "response.delta":
                            assert payload["text"] == "我已核对"
                            break
                    else:
                        raise AssertionError("response delta did not arrive before provider completion")
                assert reached_second.is_set() and not allow_finish.is_set()
                running = okay(manager.get(f"/api/v2/runs/{run_id}"))
                assert running["status"] == "running"
                with SessionLocal.begin() as db:
                    row = db.scalar(select(Ticket.id).where(Ticket.id == ticket["id"]).with_for_update(nowait=True))
                    assert row == ticket["id"]
                allow_finish.set()
                result = poll(staff, run_id)
                assert result["status"] == "succeeded" and result["mode"] == "model", result
                assert result["output"].startswith("我已核对订单与扣费记录。")
                assert result["tool_count"] == 2 and result["draft_id"]
                assert result["input_tokens"] == 84 and result["output_tokens"] == 22 and result["usage_complete"]
                with staff.stream("GET", f"/api/v2/runs/{run_id}/events", headers={"Last-Event-ID": str(cursor)}) as response:
                    replay = list(sse_items(response))
                assert all(event_id > cursor for event_id, _, _ in replay)
                assert replay[-1][1] == "run.completed"
                history = provider.requests[1]["messages"]
                assert any("多笔扣款" in (item.get("content") or "") for item in history)
                assert any("支付时间" in (item.get("content") or "") for item in history)
                assert STAFF_ONLY not in json.dumps(history, ensure_ascii=False)
                second_call = provider.requests[2]["messages"]
                assert any(f'"order_id": {order_id}' in (item.get("content") or "") for item in second_call)
                events = timeline(staff, run_id)
                assert "仅存在于协议夹具的内部字段" not in json.dumps(events, ensure_ascii=False)
        finally:
            allow_finish.set()


def test_runtime_retry_invalid_tool_and_clarification(people, monkeypatch):
    workspace, owner, employee = people
    attempts = []

    def dispatch(handler, request):
        attempts.append(request)
        tool_data = [message for message in request["messages"] if message["role"] == "tool"]
        if len(attempts) == 1:
            handler.send_response(429)
            handler.end_headers()
            return
        handler.stream_response()
        if not tool_data:
            handler.call(0, "wrong-argument", "list_orders", {"customer_id": 23})
        else:
            assert json.loads(tool_data[0]["content"])["error_code"] == "invalid_parameters"
            handler.call(0, "request-more", "request_clarification", {"question": "请提供本次需要核查的订单号。"})
        handler.finish_response("tool_calls", usage=False)

    with provider_server(monkeypatch, dispatch) as (_, endpoint), TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
        login(manager, owner)
        login(staff, employee)
        enable_model(manager, endpoint)
        ticket, _ = create_case(portal, workspace)
        run_id = begin(staff, ticket)["id"]
        result = poll(staff, run_id)
        assert result["status"] == "succeeded" and result["result_kind"] == "clarification", result
        assert result["input_tokens"] is None and result["usage_complete"] is False and result["estimated_tokens"] > 0
        events = timeline(staff, run_id)
        assert any(event["event"] == "model.failed" and event["data"]["error_code"] == "provider_rate_limited" for event in events)
        assert any(event["event"] == "tool.failed" and event["data"]["error_code"] == "invalid_parameters" for event in events)
        assert any(event["event"] == "clarification.requested" for event in events)
        detail = okay(staff.get(f"/api/v2/tickets/{ticket['id']}"))
        assert detail["status"] == "waiting_staff"
        public = okay(portal.get(f"/api/portal/tickets/{ticket['id']}"))
        assert "请提供本次需要核查的订单号" not in json.dumps(public, ensure_ascii=False)


def test_runtime_cancel_interrupts_waiting_provider_and_retries(people, monkeypatch):
    workspace, owner, employee = people
    received = Event()
    release = Event()
    blocking = [True]

    def dispatch(handler, _request):
        handler.stream_response()
        if blocking[0]:
            received.set()
            release.wait(8)
        handler.call(0, "clarify-cancel", "request_clarification", {"question": "请补充订单付款时间。"})
        handler.finish_response("tool_calls")

    with provider_server(monkeypatch, dispatch) as (_, endpoint):
        try:
            with TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
                login(manager, owner)
                login(staff, employee)
                enable_model(manager, endpoint)
                ticket, _ = create_case(portal, workspace)
                run_id = begin(staff, ticket)["id"]
                assert received.wait(4)
                cancelled = okay(staff.post(f"/api/v2/runs/{run_id}/cancel"))
                assert cancelled["cancel_requested"]
                terminal = poll(staff, run_id, timeout=4)
                assert terminal["status"] == "cancelled" and terminal["draft_id"] is None
                assert timeline(staff, run_id)[-1]["event"] == "run.cancelled"
                blocking[0] = False
                release.set()
                key = uuid4().hex
                retry = okay(staff.post(f"/api/v2/runs/{run_id}/retry", headers={"Idempotency-Key": key}), 202)
                assert retry["retry_of_id"] == run_id
                assert poll(staff, retry["id"])["status"] == "succeeded"
        finally:
            release.set()


def test_runtime_change_of_mind_blocks_legacy_inflight_draft(people, monkeypatch):
    workspace, owner, employee = people
    reached = Event()
    release = Event()

    def dispatch(handler, _request):
        handler.stream_response()
        reached.set()
        assert release.wait(7)
        handler.call(0, "clarify-stale", "request_clarification", {"question": "请确认是否继续处理。"})
        handler.finish_response("tool_calls")

    with provider_server(monkeypatch, dispatch) as (_, endpoint):
        try:
            with TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
                login(manager, owner)
                login(staff, employee)
                enable_model(manager, endpoint)
                ticket, _ = create_case(portal, workspace, "请把自动续费关掉。")
                run_id = begin(staff, ticket)["id"]
                assert reached.wait(4)
                okay(portal.post(f"/api/portal/tickets/{ticket['id']}/messages", json={"body": "我改主意，保留续费。"}), 201)
                release.set()
                result = poll(staff, run_id)
                assert result["status"] == "failed" and result["error_code"] == "context_changed"
                assert result["draft_id"] is None and result["proposal_id"] is None
                with SessionLocal() as db:
                    assert db.scalar(select(ReplyDraft).where(ReplyDraft.runtime_run_id == run_id)) is None
        finally:
            release.set()


def test_runtime_rules_duplicate_payment_hits_real_orders_and_handoff(people):
    workspace, owner, employee = people
    with TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
        login(manager, owner)
        login(staff, employee)
        knowledge(manager)
        ticket, order_id = create_case(portal, workspace, "被重复扣费了两次，要求退钱")
        run_id = begin(staff, ticket)["id"]
        result = poll(staff, run_id)
        assert (result["status"], result["mode"], result["result_kind"]) == ("succeeded", "rules", "handoff")
        events = timeline(staff, run_id)
        orders = [event["data"]["result"]["orders"] for event in events
                  if event["event"] == "tool.completed" and event["data"]["name"] == "list_orders"]
        assert orders[0][0]["order_id"] == order_id
        assert okay(staff.get(f"/api/v2/tickets/{ticket['id']}"))["status"] == "waiting_staff"
        assert okay(portal.get(f"/api/portal/tickets/{ticket['id']}"))["messages"][0]["body"] == "被重复扣费了两次，要求退钱"


def test_runtime_provider_timeout_fallback_and_expired_worker_recovery(people, monkeypatch):
    workspace, owner, employee = people
    release = Event()

    def blocked(handler, _request):
        handler.stream_response()
        release.wait(6)

    with provider_server(monkeypatch, blocked) as (_, endpoint):
        try:
            with TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
                login(manager, owner)
                login(staff, employee)
                enable_model(manager, endpoint, timeout_seconds=2, fallback_rules=True)
                ticket, _ = create_case(portal, workspace, "请查询我的订阅状态。")
                run_id = begin(staff, ticket)["id"]
                finished = poll(staff, run_id, timeout=8)
                assert finished["status"] == "succeeded" and finished["mode"] == "rules"
                assert any(event["event"] == "run.fallback" and event["data"]["error_code"] == "provider_timeout"
                           for event in timeline(staff, run_id))
                with SessionLocal.begin() as db:
                    interrupted = RuntimeRun(
                        workspace_id=workspace.id, ticket_id=ticket["id"], actor_id=employee.id, status="running",
                        idempotency_key=uuid4().hex, instruction="", lease_token=uuid4().hex,
                        lease_expires_at=utcnow() - timedelta(seconds=2),
                    )
                    db.add(interrupted)
                    db.flush()
                    interrupted_id = interrupted.id
                recovered = poll(staff, interrupted_id)
                assert recovered["status"] == "failed" and recovered["error_code"] == "worker_interrupted"
        finally:
            release.set()


def test_runtime_redirect_is_not_followed(monkeypatch):
    def redirected(handler, _request):
        handler.send_response(302)
        handler.send_header("Location", "/another-endpoint")
        handler.end_headers()

    with provider_server(monkeypatch, redirected) as (provider, endpoint):
        settings = ModelConfig(base_url=endpoint, model="fixture", timeout_seconds=2, temperature=0.2)
        with pytest.raises(GatewayError) as exc:
            OpenAICompatible().complete(
                settings, SECRET, [{"role": "user", "content": "fixture"}], [], output_limit=64,
            )
        assert exc.value.code == "provider_redirect"
        assert len(provider.requests) == 1


def test_runtime_budget_blocks_provider_run_before_new_network_call(people, monkeypatch):
    workspace, owner, employee = people

    def unreachable(_handler, _request):
        raise AssertionError("a budget-rejected run should not call the fixture model")

    with provider_server(monkeypatch, unreachable) as (provider, endpoint), TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
        login(manager, owner)
        login(staff, employee)
        enable_model(manager, endpoint, max_tokens=64, token_budget=1024)
        ticket, _ = create_case(portal, workspace, "重复扣费需要核对。" * 150)
        result = poll(staff, begin(staff, ticket)["id"])
        assert result["status"] == "failed" and result["error_code"] == "budget_exhausted"
        assert len(provider.requests) == 1, provider.requests  # The explicit synthetic capability test.


def test_runtime_refund_tool_reads_two_cumulative_partial_refunds(people):
    workspace, owner, employee = people
    with TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
        login(manager, owner)
        login(staff, employee)
        ticket, order_id = create_case(portal, workspace)
        with SessionLocal() as db:
            target = db.get(Order, order_id)
            customer_id = target.customer_id
        state = ToolState(workspace.id, customer_id, employee.role)
        args = checked_arguments("list_orders", "{}", employee.role)
        for amount, total in ((300, 300), (700, 1000)):
            certified = okay(staff.post(
                f"/api/v2/tickets/{ticket['id']}/operations", headers={"Idempotency-Key": uuid4().hex},
                json={"operation": "refund_order", "parameters": {"order_id": order_id, "amount_cents": amount},
                      "reason": "合成订单核对无误"},
            ), 201)
            decision = okay(manager.post(f"/api/v2/approvals/{certified['id']}/decision",
                                        json={"decision": "approve", "reason": "复核验收金额"}))
            assert decision["execution"]["status"] == "succeeded"
            result = invoke_tool("list_orders", args, state)
            assert result["orders"][0]["refunded_cents"] == total
        assert invoke_tool("list_orders", args, ToolState(workspace.id, customer_id + 999_999, "agent")) == {"orders": []}


def test_runtime_llm_refund_is_reviewable_proposal_and_never_an_execution(people, monkeypatch):
    workspace, owner, employee = people
    order_marker = []

    def dispatch(handler, request):
        turns = [message for message in request["messages"] if message["role"] == "tool"]
        handler.stream_response()
        if not turns:
            handler.call(0, "inspect-order", "list_orders", {})
            handler.call(1, "lookup-refund", "search_knowledge", {"query": "退款 重复扣款"})
            handler.finish_response("tool_calls")
            return
        if len(turns) == 2:
            actual = json.loads(turns[0]["content"])["orders"][0]["order_id"]
            order_marker.append(actual)
            handler.call(0, "reviewable-refund", "propose_operation", {
                "operation": "refund_order", "order_id": actual, "amount_cents": 300, "reason": "已核对客户明确申请",
            })
            handler.finish_response("tool_calls")
            return
        handler.delta({"content": "已核对退款申请，可由客服审核是否提交。"})
        handler.finish_response()

    with provider_server(monkeypatch, dispatch) as (_, endpoint), TestClient(app) as manager, TestClient(app) as staff, TestClient(app) as portal:
        login(manager, owner)
        login(staff, employee)
        enable_model(manager, endpoint)
        knowledge(manager)
        ticket, order_id = create_case(portal, workspace, "请核对订单，我已确认申请退三元。")
        run_id = begin(staff, ticket)["id"]
        result = poll(staff, run_id)
        assert order_marker == [order_id]
        assert result["status"] == "succeeded" and result["result_kind"] == "proposal" and result["proposal_id"], result
        assert any(event["event"] == "operation.proposed" and event["data"]["status"] == "draft"
                   for event in timeline(staff, run_id))
        assert manager.post(f"/api/v2/approvals/{result['proposal_id']}/decision",
                            json={"decision": "approve", "reason": "草稿不能审批"}).status_code == 409
        details = okay(staff.get(f"/api/v2/tickets/{ticket['id']}"))
        assert details["approvals"][0]["status"] == "draft" and details["approvals"][0]["execution"] is None


def test_runtime_discards_truncation_and_redacts_streamed_credentials(monkeypatch):
    def truncated(handler, _request):
        handler.stream_response()
        handler.delta({"content": f"待核验 {SECRET[:8]}"})
        handler.delta({"content": f"{SECRET[8:]} 信息"})
        handler.finish_response("length")

    with provider_server(monkeypatch, truncated) as (_, endpoint):
        settings = ModelConfig(base_url=endpoint, model="fixture", timeout_seconds=2, temperature=0.2)
        with pytest.raises(GatewayError) as exc:
            chunks = []
            OpenAICompatible().complete(
                settings, SECRET, [{"role": "user", "content": "fixture"}], [],
                output_limit=64, on_delta=chunks.append,
            )
        assert exc.value.code == "provider_truncated"
        assert SECRET not in "".join(chunks) and "[REDACTED]" in "".join(chunks)
