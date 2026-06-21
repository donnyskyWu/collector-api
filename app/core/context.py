"""请求上下文 (P1-4: 通过 contextvars 让响应工厂拿到 rid)

异步安全的全局上下文,中间件设置,响应工厂读取。
"""
from __future__ import annotations
from contextvars import ContextVar
from typing import Optional

_request_id: ContextVar[Optional[str]] = ContextVar("request_id", default="")


def get_request_id() -> str:
    return _request_id.get() or ""


def set_request_id(rid: str) -> None:
    _request_id.set(rid)
