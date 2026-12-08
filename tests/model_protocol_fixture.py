"""Loopback-only deterministic OpenAI-compatible fixture for protocol and browser verification."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import sleep


class CompatibleFixture(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, dispatch, port=0):
        super().__init__(("127.0.0.1", port), FixtureHandler)
        self.dispatch = dispatch
        self.requests = []


class FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 262144:
            self.send_error(413)
            return
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        data = json.loads(self.rfile.read(size))
        self.server.requests.append(data)
        if data.get("tool_choice") == {"type": "function", "function": {"name": "servicepilot_probe"}}:
            self.stream_response()
            self.call(0, "probe-fixture", "servicepilot_probe", {"value": "pilot-check"})
            self.finish_response("tool_calls")
            return
        try:
            self.server.dispatch(self, data)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, *_args):
        return

    def stream_response(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()

    def frame(self, packet):
        chunk = packet if isinstance(packet, str) else json.dumps(packet, ensure_ascii=False)
        self.wfile.write(f"data: {chunk}\n\n".encode())
        self.wfile.flush()

    def delta(self, content):
        self.frame({"choices": [{"index": 0, "delta": content}]})

    def call(self, index, call_id, name, arguments):
        wire = json.dumps(arguments, ensure_ascii=False)
        cut = len(wire) // 2
        self.delta({"tool_calls": [{
            "index": index, "id": call_id, "type": "function",
            "function": {"name": name, "arguments": wire[:cut]},
        }]})
        self.delta({"tool_calls": [{"index": index, "function": {"arguments": wire[cut:]}}]})

    def finish_response(self, reason="stop", usage=True):
        self.frame({"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]})
        if usage:
            self.frame({"choices": [], "usage": {"prompt_tokens": 42, "completion_tokens": 11}})
        self.frame("[DONE]")


def dispatch_browser_case(handler, request, scenario, delay):
    messages = request["messages"]
    tools = {message["tool_call_id"]: json.loads(message["content"]) for message in messages if message["role"] == "tool"}
    latest_customer = next((
        message["content"] for message in reversed(messages)
        if message["role"] == "user" and not message["content"].startswith("客服工作备注")
    ), "")
    handler.stream_response()
    sleep(delay)
    if not tools:
        if scenario == "refund":
            handler.call(0, "browser-history", "list_orders", {})
            handler.call(1, "browser-policy", "search_knowledge", {"query": "重复扣费 退款"})
        else:
            handler.call(0, "browser-subscription", "get_subscription", {})
            handler.call(1, "browser-policy", "search_knowledge", {"query": "订阅 自动续费"})
        handler.finish_response("tool_calls")
        return

    matches = tools.get("browser-policy", {}).get("matches", [])
    subscription = tools.get("browser-subscription", {})
    orders = tools.get("browser-history", {}).get("orders", [])
    proposed = tools.get("browser-proposal", {})
    if proposed.get("accepted"):
        text = "已核对当前业务记录。操作提案已生成，等待客服复核。"
    elif proposed.get("error_code"):
        text = "当前业务记录不满足操作条件，已交给客服核对。"
    elif scenario == "refund" and orders and matches:
        order = orders[0]
        if order["status"] == "paid" and order["amount_cents"] - order["refunded_cents"] >= 300:
            handler.call(0, "browser-proposal", "propose_operation", {
                "operation": "refund_order", "order_id": order["order_id"], "amount_cents": 300,
                "reason": "浏览器协议夹具验证合成退款审批，固定测试金额三元",
            })
            handler.finish_response("tool_calls")
            return
        text = "已查到客户近期订单，请确认需要复核的订单号。"
    elif subscription.get("found"):
        requested_pause = any(phrase in latest_customer for phrase in ("关掉", "关闭自动续费", "不想再续费"))
        if matches and requested_pause and subscription.get("auto_renew"):
            handler.call(0, "browser-proposal", "propose_operation", {
                "operation": "pause_renewal", "reason": "浏览器协议夹具核对客户请求与订阅状态",
            })
            handler.finish_response("tool_calls")
            return
        status = "开启" if subscription.get("auto_renew") else "关闭"
        text = f"已核对订阅，自动续费当前为{status}。"
    else:
        handler.call(0, "browser-clarification", "request_clarification", {"question": "请补充发生问题的订单号或订阅信息。"})
        handler.finish_response("tool_calls")
        return
    if matches:
        text += f" [{matches[0]['citation']}]"
    midpoint = len(text) // 2
    handler.delta({"content": text[:midpoint]})
    sleep(delay)
    handler.delta({"content": text[midpoint:]})
    # These values are fixture data and never represent actual model billing.
    handler.finish_response(usage=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8135)
    parser.add_argument("--scenario", choices=["renewal", "refund"], default="renewal")
    parser.add_argument("--delay", type=float, default=0.35)
    args = parser.parse_args()
    if not 0 <= args.delay <= 4:
        parser.error("--delay must be between 0 and 4 seconds")

    def dispatch(handler, request):
        return dispatch_browser_case(handler, request, args.scenario, args.delay)

    with CompatibleFixture(dispatch, args.port) as server:
        print(f"OpenAI-compatible protocol fixture: http://127.0.0.1:{server.server_port}/v1", flush=True)
        print("Responses are deterministic synthetic test data. No external model is called.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
