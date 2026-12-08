"""Run Chromium workbench checks against live HTTP, with optional read-only captures.

uv run --no-project --with playwright==1.65.3 python tests/browser_workbench.py
"""
import argparse
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import Page, expect, sync_playwright


SEED_TITLE = "暂停下一期自动续费"
WIDE = {"width": 1440, "height": 900}
MOBILE = {"width": 390, "height": 844}


def sign_in(page: Page, base: str, role: str = "审批员"):
    page.goto(base, wait_until="networkidle")
    expect(page.get_by_role("heading", name="登录工作台")).to_be_visible()
    page.get_by_role("button", name=f"以{role}进入", exact=True).click()
    expect(page.get_by_role("heading", name="工单收件箱")).to_be_visible()


def seeded_ticket(page: Page):
    item = page.locator(".ticket-row").filter(has_text=SEED_TITLE)
    item.click()
    expect(page.get_by_role("heading", name=SEED_TITLE, exact=True)).to_be_visible()


def screenshot(page: Page, output: Path, name: str):
    page.screenshot(path=output / name, animations="disabled")


def no_horizontal_overflow(page: Page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Document overflows horizontally"


def desktop_snapshot(page: Page, base: str, output: Path, prefix: str):
    page.goto(base, wait_until="networkidle")
    expect(page.get_by_role("heading", name="登录工作台")).to_be_visible()
    screenshot(page, output, f"{prefix}login.png")
    page.get_by_role("button", name="以审批员进入", exact=True).click()
    seeded_ticket(page)
    expect(page.get_by_role("button", name="批准并执行", exact=True)).to_be_enabled()
    expect(page.locator(".tool-step")).to_have_count(4)
    no_horizontal_overflow(page)
    screenshot(page, output, f"{prefix}workbench.png")
    page.locator(".tool-step summary").first.click()
    expect(page.locator(".tool-step[open] pre").first).to_be_visible()
    screenshot(page, output, f"{prefix}tool.png")
    page.locator(".tool-step summary").first.click()
    page.locator(".evidence-link").first.click()
    expect(page.locator(".source-list details[open]").first).to_be_visible()
    opener = page.get_by_role("button", name="批准并执行", exact=True)
    opener.click()
    dialog = page.get_by_role("dialog", name="批准并执行")
    expect(dialog).to_contain_text("林遥")
    expect(dialog).to_contain_text("关闭")
    screenshot(page, output, f"{prefix}approval-dialog.png")
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    expect(opener).to_be_focused()



def inspector_transition(page: Page, reduced: bool):
    drawer = page.get_by_role("complementary", name="工单详情")
    expect(drawer).to_be_visible()
    duration = page.locator(".workbench").evaluate(
        "element => parseFloat(getComputedStyle(element).transitionDuration)"
    )
    assert duration <= 0.01 if reduced else duration >= 0.16
    drawer.get_by_role("button", name="收起详情栏").click()
    expect(drawer).not_to_be_visible()
    page.locator(".inspector-toggle").click()
    expect(drawer.get_by_role("button", name="批准并执行")).to_be_visible()
    print(f"PASS inspector close/open, reduced_motion={reduced}, transition={duration}s")


def mobile_snapshot(browser, base: str, output: Path, prefix: str):
    page = browser.new_page(viewport=MOBILE, device_scale_factor=1, is_mobile=True, has_touch=True)
    sign_in(page, base)
    no_horizontal_overflow(page)
    screenshot(page, output, f"{prefix}mobile-queue.png")
    seeded_ticket(page)
    no_horizontal_overflow(page)
    screenshot(page, output, f"{prefix}mobile-thread.png")
    page.locator(".inspector-toggle").click()
    expect(page.get_by_role("heading", name="操作审批")).to_be_visible()
    no_horizontal_overflow(page)
    screenshot(page, output, f"{prefix}mobile-review.png")
    page.close()


def approval_flow(page: Page, output: Path, prefix: str, customer_label: str):
    search = page.get_by_role("textbox", name="搜索工单", exact=True)
    page.keyboard.press("Meta+k")
    expect(search).to_be_focused()
    search.fill("playwright-no-such-ticket")
    expect(page.get_by_text("没有匹配的工单", exact=True)).to_be_visible()
    search.fill("")
    page.get_by_role("button", name="知识库", exact=True).click()
    expect(page.get_by_role("heading", name="知识库", exact=True)).to_be_visible()
    expect(page.get_by_text("订阅续费与变更", exact=True).first).to_be_visible()
    page.get_by_role("button", name="工单收件箱", exact=True).click()

    page.locator(".create-top").click()
    modal = page.get_by_role("dialog", name="新建工单")
    customer = modal.locator("select[name=customerId]")
    customer.select_option(label=customer_label)
    title = f"浏览器验收 · {uuid4().hex[:6]}"
    modal.get_by_label("主题").fill(title)
    modal.get_by_label("客户消息").fill("请帮我核对本期账单和下次续费设置。")
    with page.expect_response(lambda response: response.url.endswith("/api/tickets") and response.request.method == "POST") as created:
        modal.get_by_role("button", name="创建工单").click()
    assert created.value.status == 201
    record = created.value.json()
    ticket_id = record["id"]
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    page.get_by_label("发给 Agent 的问题").fill("请核对订阅与最近订单。请帮我暂停自动续费。")
    with page.expect_response(lambda response: response.url.endswith(f"/api/tickets/{ticket_id}/runs")) as stream:
        page.get_by_role("button", name="运行 Agent").click()
    assert stream.value.status == 200
    assert stream.value.headers["content-type"].startswith("text/event-stream")
    raw = stream.value.text()
    for event in ("run_started", "tool", "delta", "completed"):
        assert f"event: {event}" in raw
    expect(page.get_by_role("button", name="批准并执行", exact=True)).to_be_enabled()
    expect(page.locator(".evidence-link").first).to_be_visible()

    page.get_by_role("button", name="批准并执行", exact=True).click()
    modal = page.get_by_role("dialog", name="批准并执行")
    expect(modal.get_by_label("审批理由")).to_be_focused()
    modal.get_by_label("审批理由").fill("Chrome 验收已核对客户请求和续费政策。")
    with page.expect_response(lambda response: "/api/approvals/" in response.url and response.url.endswith("/decision")) as decision:
        modal.get_by_role("button", name="确认批准并执行").click()
    assert decision.value.status == 200
    result = decision.value.json()
    assert result["status"] == "resolved"
    assert result["subscription"]["auto_renew"] is False
    assert result["approvals"][-1]["status"] == "approved"
    expect(page.get_by_text("已批准", exact=True).first).to_be_visible()

    page.reload(wait_until="networkidle")
    page.locator(".ticket-row").filter(has_text=title).click()
    expect(page.get_by_text("已批准", exact=True).first).to_be_visible()
    page.get_by_role("button", name="活动记录").click()
    expect(page.locator(".audit-list")).to_contain_text("Chrome 验收已核对客户请求")
    screenshot(page, output, f"{prefix}approved.png")
    page.get_by_role("button", name="变更状态").click()
    page.get_by_role("button", name="处理中", exact=True).click()
    expect(page.get_by_text("已更新工单状态。", exact=True)).to_be_visible()
    expect(page.locator(".thread-heading").get_by_text("处理中", exact=True)).to_be_visible()
    print(f"PASS create → persisted SSE → approve → reload → reopen; {record['code']}, {ticket_id}")


def queue_failure_recovers(page: Page, base: str):
    route = "**/api/tickets"
    page.route(route, lambda context: context.abort())
    sign_in(page, base, "客服")
    expect(page.get_by_text("无法连接服务，请检查连接后重试。", exact=True).first).to_be_visible()
    page.unroute(route)
    page.get_by_role("button", name="重试", exact=True).first.click()
    seeded_ticket(page)
    expect(page.get_by_text("等待有权限的审批员处理。", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="批准并执行", exact=True)).to_have_count(0)
    print("PASS network failure → retry and agent approval restrictions")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8123/")
    parser.add_argument("--output", type=Path, default=Path(".local/browser"))
    parser.add_argument("--prefix", default="")
    parser.add_argument("--customer", default="陈序 · chen.xu@customer.demo",
                        help="Synthetic customer with active auto-renewal for the approval test.")
    parser.add_argument("--snapshot", action="store_true", help="Capture and inspect without creating or deciding tickets.")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        errors: list[str] = []
        desktop = browser.new_page(viewport=WIDE, device_scale_factor=1, reduced_motion="no-preference")
        desktop.on("pageerror", lambda error: errors.append(str(error)))
        desktop_snapshot(desktop, args.base, args.output, args.prefix)
        inspector_transition(desktop, reduced=False)
        mobile_snapshot(browser, args.base, args.output, args.prefix)
        reduced = browser.new_page(viewport=WIDE, reduced_motion="reduce")
        sign_in(reduced, args.base)
        seeded_ticket(reduced)
        inspector_transition(reduced, reduced=True)
        reduced.close()
        if not args.snapshot:
            approval_flow(desktop, args.output, args.prefix, args.customer)
            agent = browser.new_page(viewport=WIDE)
            queue_failure_recovers(agent, args.base)
        assert not errors, errors
        browser.close()
        print(f"PASS Chrome desktop and mobile, no desktop page errors; screenshots in {args.output}")


if __name__ == "__main__":
    main()
