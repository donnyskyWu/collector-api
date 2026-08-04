"""Run Playwright coroutines on Windows when uvicorn uses SelectorEventLoop."""
from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


def _is_playwright_loop_error(exc: BaseException) -> bool:
    if isinstance(exc, NotImplementedError):
        return True
    if isinstance(exc, RuntimeError):
        msg = str(exc).lower()
        return "proactor" in msg or "subprocess" in msg or "playwright" in msg
    return False


def _reset_kuaishou_browser_singleton() -> None:
    try:
        from platforms.kuaishou import internal_api as ks_internal
        ks_internal._GLOBAL_BROWSER = None
        ks_internal._GLOBAL_CONTEXT = None
        ks_internal._PLAYWRIGHT = None
    except Exception:
        pass


def _run_in_proactor_thread(coro_factory: Callable[[], Awaitable[T]]) -> T:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    _reset_kuaishou_browser_singleton()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro_factory())
    finally:
        loop.close()
        _reset_kuaishou_browser_singleton()


async def run_playwright(coro_factory: Callable[[], Awaitable[T]]) -> T:
    """Execute Playwright on Windows in an isolated Proactor loop (uvicorn-safe)."""
    if sys.platform == "win32":
        _reset_kuaishou_browser_singleton()
        return await asyncio.to_thread(_run_in_proactor_thread, coro_factory)
    try:
        return await coro_factory()
    except (NotImplementedError, RuntimeError) as exc:
        if not _is_playwright_loop_error(exc):
            raise
        _reset_kuaishou_browser_singleton()
        return await asyncio.to_thread(_run_in_proactor_thread, coro_factory)
