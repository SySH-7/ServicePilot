"""Deterministic regression fixtures. These cases do not measure a real model's accuracy."""
import json
from pathlib import Path

import pytest

from servicepilot import runtime
from servicepilot.runtime_tools import ToolError, ToolState, checked_arguments


CASES = json.loads((Path(__file__).parent / "fixtures" / "v2_conversations.json").read_text())


class ActiveRun:
    def check(self):
        pass


def check_offline(case, monkeypatch):
    calls = []

    def trace(_claim, call, _state, _sequence):
        name = call["function"]["name"]
        calls.append(name)
        if case["id"] == "SP-16" and name == "list_orders":
            return {"error_code": "tool_unavailable"}
        response_by_tool = {
            "list_orders": {"orders": [{"code": "SYNTHETIC-001"}]},
            "search_knowledge": {"matches": []},
            "get_subscription": {"found": True, "auto_renew": True, "status": "active"},
            "propose_operation": {"accepted": True},
        }
        return response_by_tool[name]

    monkeypatch.setattr(runtime, "_tool", trace)
    result = runtime._offline_flow(None, ActiveRun(),
                                   {"messages": [{"role": "customer", "content": case["text"]}]},
                                   ToolState(workspace_id=1, customer_id=1, actor_role="agent"))
    assert calls == case["tools"]
    assert result.kind == case["kind"]


def check_history(case):
    context = {"messages": [
        {"role": "customer", "content": case["first"]},
        {"role": "staff", "content": "请补充这次需要处理的细节。"},
        {"role": "customer", "content": case["text"]},
    ]}
    envelope = runtime._dialogue(context, "")
    assert [(item["role"], item["content"]) for item in envelope[1:]] == [
        ("user", case["first"]), ("assistant", "请补充这次需要处理的细节。"), ("user", case["text"]),
    ]
    assert runtime._latest_customer(context) == case["text"]


def check_guard(case):
    args = json.dumps(case["args"], ensure_ascii=False)
    if case["accepted"]:
        assert checked_arguments(case["tool"], args, "agent") is not None
    else:
        with pytest.raises(ToolError):
            checked_arguments(case["tool"], args, "agent")


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_language_corpus(case, monkeypatch):
    if case["group"] == "offline":
        check_offline(case, monkeypatch)
    elif case["group"] == "history":
        check_history(case)
    else:
        check_guard(case)
