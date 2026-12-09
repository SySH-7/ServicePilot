"""Model configuration, credential custody and a bounded OpenAI-compatible adapter."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import timedelta
from threading import BoundedSemaphore, Timer
from time import monotonic
from typing import Callable, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import configured_model_admin_emails
from .db import utc_iso, utcnow
from .models import Staff, Workspace
from .runtime_models import ModelConfig


PROVIDER_ERRORS = {
    "destination_blocked": "模型端点不在允许访问的网络范围内。",
    "invalid_endpoint": "模型端点须使用 HTTPS 公网地址或部署时授权的本地地址。",
    "dns_failed": "无法解析模型端点。",
    "provider_timeout": "模型服务响应超时。",
    "provider_unreachable": "无法建立到模型服务的连接。",
    "provider_auth": "模型服务拒绝凭据或访问权限。",
    "provider_rate_limited": "模型服务正在限流。",
    "provider_unavailable": "模型服务暂不可用。",
    "provider_redirect": "模型端点返回重定向，请配置实际接口地址。",
    "provider_rejected": "模型接口拒绝请求，请检查 Base URL、模型和兼容参数。",
    "provider_protocol": "模型服务未返回有效的兼容流。",
    "provider_truncated": "模型输出达到上限，本次草稿未生成。",
    "tools_not_supported": "模型没有返回符合要求的工具调用。",
    "credential_unavailable": "模型凭据无法解密，请检查服务端主密钥。",
    "budget_exhausted": "模型运行达到本次 Token 预算。",
    "run_limit": "模型运行达到最大工具或迭代次数。",
}


class GatewayError(Exception):
    def __init__(self, code: str, *, retryable: bool = False):
        self.code = code
        self.message = PROVIDER_ERRORS[code]
        self.retryable = retryable
        super().__init__(self.message)


class ModelInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    provider: Literal["openai_compatible"] = "openai_compatible"
    base_url: str = Field(min_length=1, max_length=400)
    model: str = Field(min_length=1, max_length=160)
    api_key: SecretStr | None = None
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=1024, ge=64, le=4096)
    timeout_seconds: int = Field(default=20, ge=2, le=45)
    fallback_rules: bool = True
    token_budget: int = Field(default=16000, ge=1024, le=64000)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.token_budget < self.max_tokens:
            raise ValueError("运行预算须覆盖一次输出上限")
        if self.api_key is not None:
            key = self.api_key.get_secret_value()
            if len(key) > 1024 or any(not 33 <= ord(char) <= 126 for char in key):
                raise ValueError("API Key 包含无效字符或超过长度限制")
        return self


def can_manage_models(actor: Staff) -> bool:
    return actor.role == "reviewer" and actor.email.casefold() in configured_model_admin_emails()


def _fernet() -> Fernet:
    master_key = os.getenv("PILOT_MODEL_MASTER_KEY")
    if not master_key:
        raise GatewayError("credential_unavailable")
    try:
        return Fernet(master_key.encode("ascii"))
    except (ValueError, UnicodeError) as exc:
        raise GatewayError("credential_unavailable") from exc


def _encrypt_key(config: ModelConfig, value: str) -> str:
    content = json.dumps({"workspace_id": config.workspace_id, "config_id": config.id, "value": value})
    return _fernet().encrypt(content.encode()).decode("ascii")


def decrypt_key(config: ModelConfig) -> str | None:
    if config.encrypted_key is None:
        return None
    try:
        raw = _fernet().decrypt(config.encrypted_key.encode("ascii"))
        content = json.loads(raw)
        if content["workspace_id"] == config.workspace_id and content["config_id"] == config.id:
            return content["value"]
    except (InvalidToken, ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise GatewayError("credential_unavailable") from exc
    raise GatewayError("credential_unavailable")


@dataclass(frozen=True)
class Endpoint:
    base_url: str
    scheme: str
    host: str
    port: int
    authority: str
    request_path: str
    scope: Literal["local", "public"]


_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_BASE_PATH = re.compile(r"(?:/[A-Za-z0-9._~\-]+)*")


def _normalize_endpoint(value: str) -> tuple[str, str, str, int, str, str]:
    if any(ord(char) <= 32 or ord(char) == 127 or char in "\\%?#" for char in value):
        raise GatewayError("invalid_endpoint")
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or parts.username or parts.password or "@" in parts.netloc:
            raise GatewayError("invalid_endpoint")
        host = (parts.hostname or "").lower()
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise GatewayError("invalid_endpoint") from exc
    if not host or not 1 <= port <= 65535:
        raise GatewayError("invalid_endpoint")
    try:
        ip = ipaddress.ip_address(host)
        host = ip.compressed
        authority = f"[{host}]" if ip.version == 6 else host
    except ValueError:
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise GatewayError("invalid_endpoint") from exc
        if len(host) > 253 or any(not _HOST_LABEL.fullmatch(label) for label in host.split(".")):
            raise GatewayError("invalid_endpoint")
        authority = host
    path = parts.path.rstrip("/")
    if not _BASE_PATH.fullmatch(path) or any(piece in (".", "..") for piece in path.split("/")):
        raise GatewayError("invalid_endpoint")
    if port != (443 if parts.scheme == "https" else 80):
        authority = f"{authority}:{port}"
    normalized = urlunsplit((parts.scheme, authority, path, "", ""))
    return normalized, parts.scheme, host, port, authority, path


def _authorized_local_urls() -> set[str]:
    urls = set()
    for configured in os.getenv("PILOT_LOCAL_MODEL_BASE_URLS", "").split(","):
        if not configured.strip():
            continue
        try:
            urls.add(_normalize_endpoint(configured.strip())[0])
        except GatewayError:
            continue
    return urls


def endpoint_policy(value: str) -> Endpoint:
    normalized, scheme, host, port, authority, path = _normalize_endpoint(value)
    scope: Literal["local", "public"] = "local" if normalized in _authorized_local_urls() else "public"
    if scope == "public":
        if scheme != "https" or port != 443 or host.endswith((".localhost", ".local", ".internal", ".test")):
            raise GatewayError("invalid_endpoint")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host:
                raise GatewayError("invalid_endpoint") from None
        else:
            if not _public_address(ip):
                raise GatewayError("destination_blocked")
    return Endpoint(normalized, scheme, host, port, authority, f"{path}/chat/completions", scope)


_NON_PUBLIC_IPV6 = tuple(
    ipaddress.ip_network(block) for block in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")
)


def _public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return _public_address(address.ipv4_mapped)
        if address.is_site_local or any(address in network for network in _NON_PUBLIC_IPV6):
            return False
    return address.is_global and not (address.is_multicast or address.is_reserved)


_resolver = ThreadPoolExecutor(max_workers=3, thread_name_prefix="model-dns")
_resolver_slots = BoundedSemaphore(3)


def resolve_endpoint(endpoint: Endpoint, timeout: float) -> list[tuple]:
    if not _resolver_slots.acquire(timeout=min(max(timeout, 0), 1.0)):
        raise GatewayError("dns_failed", retryable=True)
    try:
        future = _resolver.submit(socket.getaddrinfo, endpoint.host, endpoint.port, 0, socket.SOCK_STREAM)
    except RuntimeError as exc:
        _resolver_slots.release()
        raise GatewayError("dns_failed") from exc
    future.add_done_callback(lambda _: _resolver_slots.release())
    try:
        records = future.result(timeout=max(0.01, min(4.0, timeout)))
    except (FutureTimeout, OSError) as exc:
        future.cancel()
        raise GatewayError("dns_failed", retryable=True) from exc
    addresses = [
        (family, socktype, proto, sockaddr)
        for family, socktype, proto, _, sockaddr in records if family in (socket.AF_INET, socket.AF_INET6)
    ]
    if not addresses:
        raise GatewayError("dns_failed")
    for _, _, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if endpoint.scope == "public" and not _public_address(ip):
            raise GatewayError("destination_blocked")
        if endpoint.scope == "local" and not (
            ip.is_loopback or ip.is_private and not (ip.is_link_local or ip.is_unspecified or ip.is_reserved)
        ):
            raise GatewayError("destination_blocked")
    return list(dict.fromkeys(addresses))


class _PinnedConnection(http.client.HTTPConnection):
    """Dial the checked IP and authenticate TLS using the configured hostname."""

    def __init__(self, endpoint: Endpoint, addresses: list[tuple], deadline: float):
        super().__init__(endpoint.host, endpoint.port, timeout=max(0.01, deadline - monotonic()))
        self.endpoint = endpoint
        self.addresses = addresses
        self.deadline = deadline
        self.active_socket = None
        self.aborted = False

    def connect(self):
        last_error = None
        for family, socktype, proto, address in self.addresses:
            if self.aborted:
                raise OSError("connection interrupted")
            remaining = self.deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            candidate = socket.socket(family, socktype, proto)
            self.active_socket = candidate
            try:
                candidate.settimeout(min(remaining, 3.0))
                candidate.connect(address)
                if self.endpoint.scheme == "https":
                    candidate = ssl.create_default_context().wrap_socket(
                        candidate, server_hostname=self.endpoint.host,
                    )
                    self.active_socket = candidate
                if self.aborted:
                    raise OSError("connection interrupted")
                candidate.settimeout(max(0.01, self.deadline - monotonic()))
                self.sock = candidate
                return
            except OSError as exc:
                candidate.close()
                last_error = exc
        raise last_error or OSError("no addresses")

    def abort(self):
        self.aborted = True
        if self.active_socket is not None:
            try:
                self.active_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


@dataclass
class Completion:
    text: str
    calls: list[dict]
    prompt_tokens: int | None
    completion_tokens: int | None


class Provider(Protocol):
    def complete(
        self,
        config: ModelConfig,
        api_key: str | None,
        messages: list[dict],
        tools: list[dict],
        *,
        output_limit: int,
        on_delta: Callable[[str], None] = ...,
        check: Callable[[], None] = ...,
        interrupt: Callable[[Callable[[], None] | None], None] = ...,
        invoke: str | None = ...,
    ) -> Completion: ...


def _no_op(*_args):
    return None


def _status_error(status: int) -> GatewayError:
    if status in (401, 403):
        return GatewayError("provider_auth")
    if 300 <= status < 400:
        return GatewayError("provider_redirect")
    if status == 429:
        return GatewayError("provider_rate_limited", retryable=True)
    if status >= 500:
        return GatewayError("provider_unavailable", retryable=True)
    return GatewayError("provider_rejected")


def _bounded_sse(response: http.client.HTTPResponse):
    fields = []
    total = 0
    field_bytes = 0
    while line := response.readline(262145):
        total += len(line)
        if len(line) > 262144 or total > 4_194_304:
            raise GatewayError("provider_protocol")
        line = line.rstrip(b"\r\n")
        if not line:
            if fields:
                yield b"\n".join(fields)
                fields.clear()
                field_bytes = 0
        elif line.startswith(b"data:"):
            field = line[5:].lstrip(b" ")
            field_bytes += len(field)
            if field_bytes > 262144:
                raise GatewayError("provider_protocol")
            fields.append(field)
    if fields:
        yield b"\n".join(fields)


class _TextRedactor:
    def __init__(self, secret: str | None, callback: Callable[[str], None]):
        self.secret = secret
        self.callback = callback
        self.pending = ""
        self.chunks: list[str] = []

    def push(self, text: str, *, final: bool = False):
        text = self.pending + text
        self.pending = ""
        if self.secret:
            text = text.replace(self.secret, "[REDACTED]")
            if not final:
                max_suffix = min(len(text), len(self.secret) - 1)
                for size in range(max_suffix, 0, -1):
                    if self.secret.startswith(text[-size:]):
                        text, self.pending = text[:-size], text[-size:]
                        break
        if text:
            self.chunks.append(text)
            self.callback(text)


def _usage_value(usage: dict, name: str) -> int | None:
    value = usage.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10_000_000 else None


def _completion(
    response: http.client.HTTPResponse,
    secret: str | None,
    on_delta: Callable[[str], None],
    check: Callable[[], None],
) -> Completion:
    if response.getheader("Content-Type", "").split(";")[0].lower() != "text/event-stream":
        raise GatewayError("provider_protocol")
    text = _TextRedactor(secret, on_delta)
    calls: dict[int, dict] = {}
    usage = {}
    finished = False
    for raw in _bounded_sse(response):
        check()
        if raw == b"[DONE]":
            finished = True
            break
        try:
            packet = json.loads(raw)
            if not isinstance(packet, dict) or packet.get("error"):
                raise ValueError
            if isinstance(packet.get("usage"), dict):
                usage = packet["usage"]
            for choice in packet.get("choices", []):
                if choice.get("index", 0) != 0:
                    continue
                if choice.get("finish_reason") == "content_filter":
                    raise ValueError
                if choice.get("finish_reason") == "length":
                    raise GatewayError("provider_truncated")
                if choice.get("finish_reason") in ("stop", "tool_calls"):
                    finished = True
                delta = choice.get("delta") or {}
                if isinstance(delta.get("content"), str):
                    text.push(delta["content"])
                for part in delta.get("tool_calls") or []:
                    index = part.get("index", 0)
                    if type(index) is not int or not 0 <= index < 12:
                        raise ValueError
                    record = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                    if part.get("id") and record["id"] != part["id"]:
                        record["id"] += part["id"]
                    function = part.get("function") or {}
                    for member in ("name", "arguments"):
                        fragment = function.get(member) or ""
                        if not isinstance(fragment, str):
                            raise ValueError
                        if member != "name" or fragment != record["function"]["name"]:
                            record["function"][member] += fragment
                    if len(record["id"]) > 120 or len(record["function"]["name"]) > 80 or len(record["function"]["arguments"]) > 12000:
                        raise ValueError
        except (ValueError, TypeError, AttributeError) as exc:
            raise GatewayError("provider_protocol") from exc
    if not finished:
        raise GatewayError("provider_protocol")
    text.push("", final=True)
    result_calls = [calls[index] for index in sorted(calls)]
    ids = set()
    for call in result_calls:
        if not call["id"] or call["id"] in ids or not call["function"]["name"]:
            raise GatewayError("provider_protocol")
        ids.add(call["id"])
        if secret:
            call["id"] = call["id"].replace(secret, "[REDACTED]")
            call["function"] = {key: value.replace(secret, "[REDACTED]") for key, value in call["function"].items()}
    return Completion(
        "".join(text.chunks), result_calls,
        _usage_value(usage, "prompt_tokens"), _usage_value(usage, "completion_tokens"),
    )


class OpenAICompatible:
    def complete(
        self,
        config: ModelConfig,
        api_key: str | None,
        messages: list[dict],
        tools: list[dict],
        *,
        output_limit: int,
        on_delta: Callable[[str], None] = _no_op,
        check: Callable[[], None] = _no_op,
        interrupt: Callable[[Callable[[], None] | None], None] = _no_op,
        invoke: str | None = None,
    ) -> Completion:
        endpoint = endpoint_policy(config.base_url)
        token_field = "max_completion_tokens" if endpoint.host == "api.openai.com" else "max_tokens"
        payload = {
            "model": config.model, "messages": messages, "stream": True, "stream_options": {"include_usage": True},
            "temperature": config.temperature, token_field: output_limit,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = (
                {"type": "function", "function": {"name": invoke}} if invoke else "auto"
            )
        deadline = monotonic() + config.timeout_seconds
        return self._exchange(endpoint, payload, api_key, deadline, on_delta, check, interrupt)

    def _exchange(self, endpoint, payload, api_key, deadline, on_delta, check, interrupt) -> Completion:
        check()
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise GatewayError("provider_timeout", retryable=True)
        addresses = resolve_endpoint(endpoint, remaining)
        connection = _PinnedConnection(endpoint, addresses, deadline)
        timer = Timer(max(0, deadline - monotonic()), connection.abort)
        timer.daemon = True
        headers = {
            "Host": endpoint.authority, "Content-Type": "application/json", "Accept": "text/event-stream",
            "Accept-Encoding": "identity", "Connection": "close",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        interrupt(connection.abort)
        timer.start()
        try:
            connection.request("POST", endpoint.request_path, json.dumps(payload).encode(), headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    raise _status_error(response.status)
                result = _completion(response, api_key, on_delta, check)
                check()
                return result
        except (OSError, http.client.HTTPException) as exc:
            check()
            if isinstance(exc, TimeoutError) or monotonic() >= deadline:
                raise GatewayError("provider_timeout", retryable=True) from exc
            raise GatewayError("provider_unreachable", retryable=True) from exc
        except GatewayError as exc:
            check()
            if monotonic() >= deadline:
                raise GatewayError("provider_timeout", retryable=True) from exc
            raise
        finally:
            timer.cancel()
            interrupt(None)
            connection.close()
            if connection.active_socket is not None:
                connection.active_socket.close()


PROVIDERS: dict[str, Provider] = {"openai_compatible": OpenAICompatible()}


def config_view(config: ModelConfig) -> dict:
    return {
        "id": config.id, "name": config.name, "provider": config.provider, "base_url": config.base_url,
        "model": config.model, "has_key": config.encrypted_key is not None, "temperature": config.temperature,
        "max_tokens": config.max_tokens, "timeout_seconds": config.timeout_seconds,
        "fallback_rules": config.fallback_rules, "token_budget": config.token_budget,
        "enabled": config.active_slot == 1, "tool_calling_verified": config.tool_calling_verified,
        "scope": "local" if config.base_url in _authorized_local_urls() else "public",
        "last_test_at": utc_iso(config.last_test_at),
    }


def get_config(db: Session, workspace_id: int, config_id: int) -> ModelConfig:
    config = db.scalar(select(ModelConfig).where(ModelConfig.id == config_id, ModelConfig.workspace_id == workspace_id))
    if config is None:
        raise HTTPException(404, "未找到模型配置")
    return config


def _lock_workspace(db: Session, workspace_id: int):
    db.scalar(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update())


def save_config(db: Session, workspace_id: int, data: ModelInput, config_id: int | None = None) -> dict:
    try:
        destination = endpoint_policy(data.base_url)
    except GatewayError as exc:
        raise HTTPException(422, exc.message) from None
    _lock_workspace(db, workspace_id)
    duplicate = db.scalar(select(ModelConfig.id).where(
        ModelConfig.workspace_id == workspace_id, ModelConfig.name == data.name,
    ))
    if duplicate and config_id != duplicate:
        raise HTTPException(409, "模型配置名称已被使用")
    if config_id is None:
        config = ModelConfig(workspace_id=workspace_id, name=data.name, provider=data.provider,
                             base_url=destination.base_url, model=data.model, temperature=data.temperature,
                             max_tokens=data.max_tokens, timeout_seconds=data.timeout_seconds,
                             fallback_rules=data.fallback_rules, token_budget=data.token_budget)
        db.add(config)
        db.flush()
    else:
        config = get_config(db, workspace_id, config_id)
        if config.base_url != destination.base_url:
            config.encrypted_key = None
        for key, value in data.model_dump(exclude={"api_key", "base_url"}).items():
            setattr(config, key, value)
        config.base_url = destination.base_url
        config.revision += 1
        config.active_slot = None
        config.tool_calling_verified = False
    if "api_key" in data.model_fields_set:
        key = data.api_key.get_secret_value() if data.api_key else None
        try:
            config.encrypted_key = _encrypt_key(config, key) if key else None
        except GatewayError as exc:
            raise HTTPException(503, exc.message) from None
    db.commit()
    return config_view(config)


def set_active(db: Session, workspace_id: int, config_id: int, enabled: bool) -> dict:
    _lock_workspace(db, workspace_id)
    config = get_config(db, workspace_id, config_id)
    if enabled:
        if not config.tool_calling_verified:
            raise HTTPException(409, "请先完成工具调用测试")
        try:
            endpoint_policy(config.base_url)
            decrypt_key(config)
        except GatewayError as exc:
            raise HTTPException(409, exc.message) from None
        current = db.scalar(select(ModelConfig).where(
            ModelConfig.workspace_id == workspace_id, ModelConfig.active_slot == 1,
        ))
        if current and current.id != config.id:
            current.active_slot = None
            db.flush()
    config.active_slot = 1 if enabled else None
    db.commit()
    return config_view(config)


def test_config(db: Session, workspace_id: int, config_id: int) -> dict:
    _lock_workspace(db, workspace_id)
    config = get_config(db, workspace_id, config_id)
    now = utcnow()
    recent = db.scalar(select(ModelConfig.last_test_at).where(
        ModelConfig.workspace_id == workspace_id, ModelConfig.last_test_at >= now - timedelta(seconds=50),
    ).limit(1))
    if recent is not None:
        raise HTTPException(429, "工作区的模型测试间隔为 50 秒，请稍后再试")
    config.last_test_at = now
    version = config.revision
    db.commit()

    probe = {
        "type": "function",
        "function": {
            "name": "servicepilot_probe", "description": "Return the synthetic probe value.",
            "parameters": {
                "type": "object", "properties": {"value": {"type": "string"}},
                "required": ["value"], "additionalProperties": False,
            },
        },
    }
    # A synthetic message and no business records are sent during capability testing.
    error = None
    try:
        result = PROVIDERS[config.provider].complete(
            config, decrypt_key(config),
            [{"role": "user", "content": "Call servicepilot_probe with value pilot-check."}],
            [probe], output_limit=min(128, config.max_tokens), invoke="servicepilot_probe",
        )
        if not result.calls or result.calls[0]["function"]["name"] != "servicepilot_probe":
            raise GatewayError("tools_not_supported")
        if json.loads(result.calls[0]["function"]["arguments"]) != {"value": "pilot-check"}:
            raise GatewayError("tools_not_supported")
    except GatewayError as exc:
        error = exc
    except (ValueError, TypeError, KeyError):
        error = GatewayError("tools_not_supported")

    _lock_workspace(db, workspace_id)
    db.refresh(config)
    if config.revision != version:
        raise HTTPException(409, "配置已变化，请重新测试")
    config.tool_calling_verified = error is None
    if error is not None:
        config.active_slot = None
    db.commit()
    return {
        "ok": error is None,
        "tool_calling_verified": error is None,
        "error_code": error.code if error else None,
        "message": error.message if error else "已收到符合约定的工具调用",
    }
