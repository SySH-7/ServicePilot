"""Bounded support agent. Read tools accept only the ticket's customer and workspace."""

import json
import logging
import os
import re
from dataclasses import dataclass
from time import perf_counter_ns
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import utcnow
from .models import Customer, Document, Subscription, Ticket
from .read_models import document_view, latest_order, order_view, subscription_view


logger = logging.getLogger(__name__)

TOOL_LABELS = {
    "classify_intent": "识别咨询意图",
    "search_knowledge": "检索服务知识库",
    "get_account": "查询客户账户",
    "get_order": "核对最近订单",
    "get_subscription": "核验订阅状态",
}
PLANS = {
    "renewal": ("search_knowledge", "get_account", "get_order", "get_subscription"),
    "billing": ("search_knowledge", "get_account", "get_order"),
    "account": ("search_knowledge", "get_account"),
    "general": ("search_knowledge", "get_account"),
}
PAUSE_PHRASES = (
    "关闭自动续费", "暂停自动续费", "取消自动续费", "停止自动续费", "不再续费",
    "暂停续费", "关掉自动续费", "取消下次续费", "暂停下一期续费", "关闭续费", "disable auto-renew",
)
AMBIGUOUS_PHRASES = (
    "怎么", "如何", "为什么", "会怎样", "会不会", "是否", "能否", "可以吗", "请问", "如果",
    "不要关闭", "不用关闭", "不想关闭", "不能关闭", "不要取消", "不要暂停",
    "不想取消", "暂时不取消", "不用取消", "不取消", "先别", "别关闭", "别暂停",
    "继续续费", "保留续费", "不需要关闭", "how", "what if", "don't",
)
UNSAFE_PAUSE_CONTEXT = ("退款", "退费", "永久删除", "注销账户", "refund")


@dataclass
class AgentResult:
    status: str
    mode: str
    answer: str
    steps: list[dict]
    documents: list[Document]
    subscription: Subscription | None = None
    request_pause: bool = False
    handoff: bool = False


def rule_intent(question: str) -> str:
    for intent, terms in (
        ("renewal", ("续费", "订阅", "到期", "renew", "subscription", "套餐")),
        ("billing", ("账单", "订单", "退款", "退费", "扣款", "支付", "invoice", "order")),
        ("account", ("账号", "账户", "登录", "邀请", "权限", "验证", "account", "login")),
    ):
        if any(term in question for term in terms):
            return intent
    return "general"


def is_pause_request(question: str) -> bool:
    cleaned = re.sub(r"\s+", "", question)
    if any(word in cleaned for word in AMBIGUOUS_PHRASES + UNSAFE_PAUSE_CONTEXT):
        return False
    sentences = re.split(r"[。！!？?，,；;：:]", cleaned)
    phrases = tuple(word.replace(" ", "") for word in PAUSE_PHRASES)
    prefixes = ("请帮我把", "请帮我", "请把", "帮我把", "帮我", "我想", "我要", "我希望", "请")
    return any(
        sentence in phrases
        or any(sentence.removeprefix(prefix).startswith(phrases) for prefix in prefixes if sentence.startswith(prefix))
        for sentence in sentences
    )


def configured_model_intent(question: str) -> str | None:
    """An optional classifier is called only when both deployment settings are present."""
    base_url = os.getenv("PILOT_MODEL_BASE_URL")
    model = os.getenv("PILOT_MODEL_NAME")
    if not base_url or not model:
        return None
    endpoint = base_url.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    key = os.getenv("PILOT_MODEL_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {
        "model": model,
        "temperature": 0,
        "stream": False,
        "messages": [
            {
                "role": "system",
                "content": "将客服问题归为以下一个英文单词：renewal, billing, account, general。只输出该单词。",
            },
            {"role": "user", "content": question},
        ],
    }
    request = Request(endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urlopen(request, timeout=3) as response:
        data = json.loads(response.read(32768))
    intent = data["choices"][0]["message"]["content"].strip().lower()
    if intent not in PLANS:
        raise ValueError("model returned a category outside the configured allowlist")
    return intent


def search_knowledge(db: Session, workspace_id: int, normalized: str) -> list[Document]:
    documents = db.scalars(select(Document).where(Document.workspace_id == workspace_id)).all()

    def relevance(document: Document) -> int:
        return sum(min(len(keyword), 6) for keyword in document.keywords if keyword.casefold() in normalized)

    ranked = sorted(((relevance(doc), doc.id, doc) for doc in documents), key=lambda item: (-item[0], item[1]))
    return [doc for score, _, doc in ranked[:2] if score > 0]


def _tool_step(steps: list[dict], tool: str, inputs: dict, started: int, output: dict | None, error: str | None = None):
    steps.append({
        "position": len(steps) + 1,
        "tool": tool,
        "label": TOOL_LABELS[tool],
        "status": "failed" if error else "succeeded",
        "input": inputs,
        "output": output,
        "error": error,
        "duration_ms": max(0, (perf_counter_ns() - started) // 1_000_000),
        "created_at": utcnow(),
    })


def execute_agent(
    db: Session, ticket: Ticket, question: str, already_pending: bool, *, allow_model: bool = True,
) -> AgentResult:
    started = perf_counter_ns()
    normalized = question.casefold()
    intent = rule_intent(normalized)
    wants_pause = is_pause_request(normalized)
    mode = "rules"
    steps: list[dict] = []

    try:
        model_intent = configured_model_intent(question) if allow_model else None
        if model_intent:
            intent = "renewal" if wants_pause else model_intent
            mode = "model"
            _tool_step(steps, "classify_intent", {"mode": "model"}, started, {"intent": intent})
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        logger.warning("Optional model classifier unavailable; continuing with the local planner")
        _tool_step(steps, "classify_intent", {"mode": "model"}, started, None, "分类模型不可用，已使用本地规则")

    documents = []
    customer = None
    order = None
    subscription = None
    for tool in PLANS[intent]:
        step_started = perf_counter_ns()
        inputs = {"query": question} if tool == "search_knowledge" else {"customer_id": ticket.customer_id}
        try:
            with db.begin_nested():
                if tool == "search_knowledge":
                    documents = search_knowledge(db, ticket.workspace_id, normalized)
                    output = {"matches": [document_view(document) for document in documents]}
                elif tool == "get_account":
                    customer = db.scalar(
                        select(Customer).where(Customer.id == ticket.customer_id, Customer.workspace_id == ticket.workspace_id)
                    )
                    if customer is None:
                        raise LookupError("ticket customer is missing")
                    output = {"name": customer.name, "company": customer.company, "status": customer.status, "plan": customer.plan}
                elif tool == "get_order":
                    order = latest_order(db, ticket.customer_id)
                    output = {"order": order_view(order) if order is not None else None}
                else:
                    subscription = db.scalar(select(Subscription).where(Subscription.customer_id == ticket.customer_id))
                    output = {"subscription": subscription_view(subscription) if subscription is not None else None}
        except Exception:
            logger.exception("Read tool %s failed on ticket %s", tool, ticket.id)
            _tool_step(steps, tool, inputs, step_started, None, "查询暂时失败")
            return AgentResult("failed", mode, "业务查询未完成，已转人工继续核对。", steps, documents, handoff=True)
        _tool_step(steps, tool, inputs, step_started, output)

    if customer is None or not documents:
        return AgentResult("succeeded", mode, "当前知识库没有匹配到可引用的处理依据，已转人工补充核对。", steps, documents, handoff=True)

    citations = "\n".join(f"[{number}] {doc.title} · {doc.section}" for number, doc in enumerate(documents, 1))
    result = AgentResult("succeeded", mode, "", steps, documents, subscription=subscription)
    policy_index = next((idx for idx, doc in enumerate(documents, 1) if doc.slug == "renewal-policy"), None)
    if intent != "billing" and any(term in normalized for term in UNSAFE_PAUSE_CONTEXT):
        lead = "这条请求含有需要人工核对的操作，已转人工。"
        result.handoff = True
    elif intent == "renewal" and subscription is not None:
        plan = subscription.plan
        if not subscription.auto_renew:
            lead = f"已核验 {plan} 订阅，当前自动续费已关闭。到期后不会自动续费。"
        elif subscription.status != "active":
            lead = f"已核验 {plan} 订阅，当前订阅已到期，已转人工核对续费记录。"
            result.handoff = True
        elif already_pending:
            lead = f"已核验 {plan} 订阅。这个工单已有一项待审批操作。"
        elif wants_pause and policy_index is not None and customer.status == "active":
            payment_note = f"最近一笔订单 {order.code} 已支付。" if order and order.status == "paid" else ""
            lead = (
                f"已核验 {plan} 订阅和账户状态。{payment_note}"
                "可以暂停下期自动续费，当前订阅权益持续到期。"
                f"依据续费规则 [{policy_index}]，我已提交审批。审批通过后，系统才会更新续费设置。"
            )
            result.request_pause = True
        else:
            lead = f"已核验 {plan} 订阅，当前已启用自动续费。{documents[0].excerpt} [1]"
            if wants_pause:
                lead += "当前工单的数据不满足自动提案条件，已转人工确认。"
                result.handoff = True
    elif intent == "renewal":
        lead = "该账户没有可核验的订阅，已转人工查证。"
        result.handoff = True
    elif intent == "billing":
        states = {"paid": "已支付", "pending": "待支付", "failed": "支付失败"}
        order_text = f"最近一笔订单 {order.code} 的状态为{states.get(order.status, order.status)}。" if order else "未查询到该账户的订单。"
        lead = f"{order_text}{documents[0].excerpt} [1]"
        result.handoff = order is None or any(term in normalized for term in ("退款", "退费", "refund"))
        if result.handoff:
            lead += "这条工单已转人工核对。"
    else:
        lead = f"{documents[0].excerpt} [1]"
        if intent == "account" and customer.status == "restricted":
            lead += "该账户当前受限，已转人工复核。"
            result.handoff = True
    result.answer = f"{lead}\n\n参考依据\n{citations}"
    return result
