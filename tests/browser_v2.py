"""Chrome E2E against a writable synthetic V2 test database and loopback model fixture."""
import argparse
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from playwright.sync_api import Browser, Page, expect, sync_playwright


DEMO_PASSWORD = "PilotDemo!2026"
VIEWPORT = {"width": 1440, "height": 900}
NOTE = "独立浏览器验收内部备注，只能由客服查看。"


def screenshot(page: Page, out: Path, name: str):
    page.screenshot(path=out / f"{name}.png", animations="disabled")


def request_action(page: Page, path: str, status: int, click):
    with page.expect_response(lambda response: response.url.endswith(path) and response.request.method in {"POST", "PATCH", "PUT"}) as reply:
        click()
    response = reply.value
    assert response.status == status, (path, response.status, response.text())
    return response.json() if status != 204 else None


def staff_session(browser: Browser, base: str, title: str):
    page = browser.new_page(viewport=VIEWPORT)
    page.set_default_timeout(7000)
    page.goto(base, wait_until="networkidle")
    page.get_by_role("button", name=title, exact=True).click()
    expect(page.get_by_role("heading", name="工单收件箱", exact=True)).to_be_visible()
    return page


def configure_model(page: Page, base: str, fixture: str, suffix: str, out: Path, reuse: bool):
    page.goto(base + "#settings", wait_until="networkidle")
    if reuse:
        configs = page.request.get(base + "api/v2/models").json()["items"]
        config = next(row for row in configs if row["base_url"] == fixture and row["enabled"]
                      and row["tool_calling_verified"] and row["model"] == "servicepilot-local-fixture")
        expect(page.get_by_role("heading", name=config["name"], exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="停用模型", exact=True)).to_be_visible()
        screenshot(page, out, "settings-verified")
        return
    page.get_by_role("button", name="新增模型", exact=True).click()
    dialog = page.get_by_role("dialog", name="新增模型")
    name = f"本地协议夹具 {suffix}"
    dialog.get_by_label("显示名称").fill(name)
    dialog.get_by_label("Base URL").fill(fixture)
    dialog.get_by_label("模型 ID").fill("servicepilot-local-fixture")
    dialog.get_by_label("API Key", exact=True).fill("synthetic-e2e-key")
    config = request_action(page, "/api/v2/models", 201, dialog.get_by_role("button", name="保存模型").click)
    assert "synthetic-e2e-key" not in str(config)
    expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
    probe = request_action(page, f"/api/v2/models/{config['id']}/test", 200,
                           page.get_by_role("button", name="测试连接与工具").click)
    assert probe["ok"] and probe["tool_calling_verified"]
    request_action(page, f"/api/v2/models/{config['id']}/activate", 200,
                   page.get_by_role("button", name="启用模型", exact=True).click)
    expect(page.get_by_role("button", name="停用模型", exact=True)).to_be_visible()
    expect(page.get_by_text("•••••••• 已设置", exact=True)).to_be_visible()
    screenshot(page, out, "settings-verified")


def customer_ticket(browser: Browser, base: str, suffix: str, out: Path):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page.set_default_timeout(7000)
    page.goto(base + "#portal", wait_until="networkidle")
    page.get_by_role("button", name="注册新客户", exact=True).click()
    page.get_by_label("姓名").fill("独立验收客户")
    page.get_by_label("邮箱").fill(f"e2e-{suffix}@example.test")
    page.get_by_label("密码").fill(DEMO_PASSWORD)
    account = request_action(page, "/api/portal/register", 201, page.get_by_role("button", name="注册并进入").click)
    expect(page.get_by_text("还没有工单", exact=True)).to_be_visible()
    title = f"续费跟进 · {suffix}"
    ticket = submit_ticket(page, title, "我的下个账期需要处理一下，麻烦先帮我看看。")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    screenshot(page, out, "portal-new-ticket")
    return page, account, ticket


def submit_ticket(page: Page, title: str, body: str) -> dict:
    page.get_by_role("button", name="提交工单", exact=True).click()
    page.get_by_label("主题").fill(title)
    page.get_by_label("问题和期望的处理结果").fill(body)
    ticket = request_action(page, "/api/portal/tickets", 201, page.get_by_role("button", name="提交给客服").click)
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    return ticket


def run_case(staff: Page, base: str, ticket_id: int, expected: str, out: Path):
    enqueue = request_action(staff, f"/api/v2/tickets/{ticket_id}/runs", 202,
                             staff.get_by_role("button", name="运行 Agent", exact=True).click)
    run_id = enqueue["id"]
    expect(staff.get_by_role("list", name="运行事件").locator("[data-event='tool.started']").first).to_be_visible(timeout=12000)
    if expected == "proposal":
        screenshot(staff, out, "workbench-live")
    limit = monotonic() + 14
    while monotonic() < limit:
        response = staff.request.get(base + f"api/v2/runs/{run_id}")
        assert response.ok, response.text()
        record = response.json()
        if record["status"] not in {"queued", "running"}:
            break
        sleep(0.09)
    else:
        raise AssertionError("run did not reach a terminal state")
    assert record["status"] == "succeeded" and record["result_kind"] == expected, record
    assert record["mode"] == "model"
    timeline = staff.request.get(base + f"api/v2/runs/{run_id}/timeline").json()["items"]
    kinds = [row["event"] for row in timeline]
    assert "run.started" in kinds and "tool.completed" in kinds and "run.completed" in kinds
    print(f"run #{run_id}: {expected}, {record['tool_count']} validated tool calls")
    return record


def followup(page: Page, base: str, title: str):
    page.goto(base + "#portal", wait_until="networkidle")
    page.reload(wait_until="networkidle")
    page.get_by_role("button", name=title).click()
    expect(page.get_by_role("heading", name=title)).to_be_visible()


def run(browser: Browser, base: str, fixture: str, out: Path, reuse: bool):
    suffix = uuid4().hex[:7]
    reviewer = staff_session(browser, base, "演示审核")
    configure_model(reviewer, base, fixture, suffix, out, reuse)
    customer, account, ticket = customer_ticket(browser, base, suffix, out)
    ticket_id = ticket["id"]
    title = ticket["title"]
    agent = staff_session(browser, base, "演示客服")
    agent.goto(base + f"#tickets/{ticket_id}", wait_until="networkidle")
    expect(agent.get_by_role("heading", name=title)).to_be_visible()
    run_case(agent, base, ticket_id, "clarification", out)
    agent.get_by_role("button", name="客户会话", exact=True).click()
    expect(agent.get_by_role("heading", name="澄清草稿")).to_be_visible()
    agent.get_by_role("button", name="审核并编辑").click()
    question = "请补充需要处理的订阅和期望操作。"
    agent.get_by_role("textbox", name="正式回复内容", exact=True).fill(question)
    sent = request_action(agent, f"/api/v2/tickets/{ticket_id}/messages", 201,
                          agent.get_by_role("button", name="发送回复", exact=True).click)
    assert sent["status"] == "waiting_customer"
    screenshot(agent, out, "workbench-clarification")

    # Finance fixture setup is performed against the normal API in the browser's reviewer context.
    created = reviewer.request.put(base + f"api/v2/business/customers/{account['id']}/subscription",
                                   data={"plan": "Team", "auto_renew": True})
    assert created.status == 201, created.text()
    followup(customer, base, title)
    expect(customer.get_by_text(question, exact=True)).to_be_visible()
    customer.get_by_label("追加回复").fill("这次请帮我把 Team 套餐的自动续费关掉。")
    request_action(customer, f"/api/portal/tickets/{ticket_id}/messages", 201,
                   customer.get_by_role("button", name="发送回复", exact=True).click)

    agent.reload(wait_until="networkidle")
    proposal_run = run_case(agent, base, ticket_id, "proposal", out)
    approval_id = proposal_run["proposal_id"]
    agent.get_by_role("button", name="证据与审批", exact=True).click()
    agent.get_by_role("button", name="提交审批", exact=True).click()
    dialog = agent.get_by_role("dialog", name="提交独立审批")
    dialog.get_by_label("理由").fill("已核对客户补充的请求以及当前订阅。")
    submitted = request_action(agent, f"/api/v2/approvals/{approval_id}/submit", 200,
                               dialog.get_by_role("button", name="提交独立审批", exact=True).click)
    assert submitted["status"] == "pending"
    expect(agent.get_by_text("需由其他审核人决定", exact=True)).to_be_visible()

    reviewer.goto(base + "#approvals", wait_until="networkidle")
    reviewer.reload(wait_until="networkidle")
    reviewer.locator(".sp-list").get_by_role("button").filter(has_text=title).click()
    reviewer.get_by_role("button", name="批准", exact=True).click()
    dialog = reviewer.get_by_role("dialog", name="批准操作")
    expect(dialog.get_by_text("暂停自动续费", exact=False)).to_be_visible()
    dialog.get_by_label("理由").fill("浏览器验收确认工作区客户、影响和产品规则。")
    screenshot(reviewer, out, "approval-dialog")
    decision = request_action(reviewer, f"/api/v2/approvals/{approval_id}/decision", 200,
                              dialog.get_by_role("button", name="批准操作", exact=True).click)
    assert decision["status"] == "approved" and decision["execution"]["status"] == "succeeded"
    expect(reviewer.get_by_text("事务执行", exact=False)).to_be_visible()
    screenshot(reviewer, out, "approval-executed")

    agent.goto(base + f"#tickets/{ticket_id}", wait_until="networkidle")
    agent.get_by_role("button", name="客户会话", exact=True).click()
    agent.get_by_role("button", name="内部备注", exact=True).click()
    agent.get_by_role("textbox", name="内部备注内容").fill(NOTE)
    request_action(agent, f"/api/v2/tickets/{ticket_id}/messages", 201,
                   agent.get_by_role("button", name="保存备注", exact=True).click)
    reply_text = "已按您的要求关闭下期自动续费，本期权益保持不变。"
    agent.get_by_role("button", name="正式回复", exact=True).click()
    agent.get_by_role("textbox", name="正式回复内容").fill(reply_text)
    sent = request_action(agent, f"/api/v2/tickets/{ticket_id}/messages", 201,
                          agent.get_by_role("button", name="发送回复", exact=True).click)
    assert sent["status"] == "reply_sent" and sent["subscription"]["auto_renew"] is False
    followup(customer, base, title)
    expect(customer.get_by_text(reply_text, exact=True)).to_be_visible()
    expect(customer.get_by_text(NOTE, exact=True)).to_have_count(0)
    confirm = request_action(customer, f"/api/portal/tickets/{ticket_id}/confirm", 200,
                             customer.get_by_role("button", name="确认已解决", exact=True).click)
    assert confirm["status"] == "confirmed"
    screenshot(customer, out, "portal-confirmed")

    agent.reload(wait_until="networkidle")
    archived = request_action(agent, f"/api/v2/tickets/{ticket_id}", 200,
                              agent.get_by_role("button", name="归档", exact=True).click)
    assert archived["status"] == "archived"
    screenshot(agent, out, "workbench-archived")
    print(f"PASS {ticket['code']}: registered → clarified → customer reply → LLM tool draft → staff submit → independent approval → actual change → public reply → customer confirmed → archived")
    refund_case(reviewer, customer, agent, base, account["id"], suffix, out)


def refund_case(reviewer: Page, customer: Page, agent: Page, base: str, customer_id: int, suffix: str, out: Path):
    business_url = base + f"api/v2/business/customers/{customer_id}"
    order_code = f"WEB-{suffix}"
    created = reviewer.request.post(business_url + "/orders", data={"code": order_code, "amount_cents": 2500})
    assert created.status == 201, created.text()
    order_id = created.json()["id"]

    title = f"合成重复扣费核查 · {suffix}"
    ticket = submit_ticket(customer, title, "这一笔合成订单需要复核，我要求退还 3.90 元。")
    ticket_id = ticket["id"]
    agent.goto(base + f"#tickets/{ticket_id}", wait_until="networkidle")
    expect(agent.get_by_role("heading", name=title, exact=True)).to_be_visible()
    agent.get_by_role("button", name="业务提案", exact=True).click()
    dialog = agent.get_by_role("dialog", name="发起业务提案")
    dialog.get_by_label("操作类型").select_option("refund_order")
    dialog.locator("select[name=order_id]").select_option(str(order_id))
    dialog.get_by_label("退款金额（元）").fill("3.90")
    dialog.get_by_label("提案理由").fill("合成订单验收，客户确认退款金额为 390 分。")
    proposal = request_action(agent, f"/api/v2/tickets/{ticket_id}/operations", 201,
                              dialog.get_by_role("button", name="提交审批").click)
    assert proposal["status"] == "pending" and proposal["risk"] == "high"

    reviewer.goto(base + "#approvals", wait_until="networkidle")
    reviewer.reload(wait_until="networkidle")
    reviewer.locator(".sp-list").get_by_role("button").filter(has_text=title).click()
    reviewer.get_by_role("button", name="批准", exact=True).click()
    dialog = reviewer.get_by_role("dialog", name="批准操作")
    dialog.get_by_label("理由").fill("核对合成订单及可退余额，批准这次部分退款。")
    result = request_action(reviewer, f"/api/v2/approvals/{proposal['id']}/decision", 200,
                            dialog.get_by_role("button", name="批准操作", exact=True).click)
    assert result["status"] == "approved" and result["execution"]["status"] == "succeeded"
    detail = reviewer.request.get(business_url).json()
    assert any(row["order_id"] == order_id and row["amount_cents"] == 390 for row in detail["refunds"])
    expect(reviewer.get_by_text("事务执行", exact=False)).to_be_visible()
    screenshot(reviewer, out, "refund-executed")
    print(f"PASS {ticket['code']}: new synthetic order → high-risk partial refund → independent approval → 390 cent ledger entry")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Isolated synthetic test site.")
    parser.add_argument("--fixture", default="http://127.0.0.1:8135/v1")
    parser.add_argument("--reuse-model", action="store_true", help="Reuse the verified enabled loopback fixture after an interrupted test.")
    parser.add_argument("--out", type=Path, default=Path(".local/v2-browser"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        run(browser, args.base.rstrip("/") + "/", args.fixture, args.out, args.reuse_model)
        browser.close()


if __name__ == "__main__":
    main()
