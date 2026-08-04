"""微信公众号后台账号池：健康选择、资源冷却与有限故障转移。"""

from __future__ import annotations

from dataclasses import dataclass
import random
import time
from typing import Any, Callable

from app.core.account.registry import get_registry

from .scraper import get_active_cooldown, set_cooldown


@dataclass(frozen=True)
class PoolAccount:
    account_id: str
    session: dict[str, str]
    last_alive: str = ""


@dataclass(frozen=True)
class PoolResult:
    data: Any
    account_id: str
    attempts: int


def _is_frequency_control(exc: Exception) -> bool:
    message = str(exc).lower()
    return "freq control" in message or "频控" in message


def _is_retryable_content_failure(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(
        marker in message
        for marker in ("empty_content", "blocked_page", "network_error", "正文为空", "验证页")
    )


def _is_session_expired(exc: Exception) -> bool:
    message = str(exc).lower()
    signals = ("未登录", "登录失效", "cookie失效", "cookie expired", "invalid session")
    return any(signal in message for signal in signals)


def select_accounts(resource: str, exclude: set[str] | None = None) -> list[PoolAccount]:
    """返回可用于指定微信资源的账号，冷却和失效账号不会入选。"""
    registry = get_registry()
    excluded = exclude or set()
    candidates: list[PoolAccount] = []
    for record in registry.list_by_platform("wechat_mp"):
        account_id = str(record.get("account_id") or "")
        if not account_id or account_id in excluded or record.get("status") != "active":
            continue
        credential = registry.get_credential(account_id) or {}
        cookie = str(credential.get("cookie") or "")
        token = str(credential.get("token") or "")
        if not cookie or not token:
            continue
        session = {"cookie": cookie, "token": token}
        if get_active_cooldown(resource, account_id, session):
            continue
        candidates.append(
            PoolAccount(
                account_id=account_id,
                session=session,
                last_alive=str(record.get("last_alive") or ""),
            )
        )
    candidates.sort(key=lambda item: item.last_alive)
    return candidates


def execute_with_failover(
    resource: str,
    operation: Callable[[dict[str, str]], Any],
    max_attempts: int = 2,
    cooldown_seconds: int = 300,
) -> PoolResult:
    """执行账号相关操作；仅频控或会话失效时切换，且默认最多两个账号。"""
    registry = get_registry()
    attempted: set[str] = set()
    last_error: Exception | None = None
    for attempt in range(1, max(int(max_attempts), 1) + 1):
        candidates = select_accounts(resource, attempted)
        if not candidates:
            break
        account = candidates[0]
        attempted.add(account.account_id)
        try:
            data = operation(account.session)
            registry.touch(account.account_id)
            return PoolResult(data=data, account_id=account.account_id, attempts=attempt)
        except Exception as exc:
            last_error = exc
            if _is_frequency_control(exc):
                set_cooldown(
                    resource,
                    account.account_id,
                    account.session,
                    cooldown_seconds,
                    str(exc),
                )
            elif _is_session_expired(exc):
                registry.mark_expired(account.account_id)
            elif not _is_retryable_content_failure(exc):
                raise
            if attempt < max_attempts:
                time.sleep(random.uniform(0.3, 0.8))

    if last_error is not None:
        raise RuntimeError(f"公众号账号池暂时不可用：{last_error}") from last_error
    raise RuntimeError("没有可用的微信公众号后台账号，请扫码添加账号或等待冷却结束")
