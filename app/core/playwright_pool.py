"""全局 Playwright 实例池

供 QR 管理器和签名引擎共享同一个 Playwright 实例，
避免每个模块各自启动 Playwright（每个约 200MB 内存）。
"""

from __future__ import annotations
import asyncio
import logging

logger = logging.getLogger("collector.playwright")

_playwright: object = None
_start_lock = asyncio.Lock()
_ref_count = 0


async def acquire() -> object:
    """获取共享 Playwright 实例。首次调用时启动。"""
    global _playwright, _ref_count
    if _playwright is not None:
        _ref_count += 1
        return _playwright
    async with _start_lock:
        if _playwright is not None:
            _ref_count += 1
            return _playwright
        from playwright.async_api import async_playwright
        pw = await async_playwright().start()
        _playwright = pw
        _ref_count = 1
        logger.info("Playwright 实例已启动 (ref=1)")
        return _playwright


async def release():
    """释放引用。ref=0 时关闭 Playwright。"""
    global _ref_count, _playwright
    _ref_count = max(0, _ref_count - 1)
    if _ref_count == 0 and _playwright is not None:
        pw = _playwright
        _playwright = None
        try:
            await pw.stop()
            logger.info("Playwright 实例已关闭")
        except Exception as e:
            logger.warning("Playwright 关闭异常: %s", e)


async def ensure_running() -> bool:
    """确保 Playwright 正在运行。失败返回 False。"""
    try:
        await acquire()
        return True
    except Exception as e:
        logger.error("Playwright 启动失败: %s", e)
        return False


async def stop():
    """强制停止所有 Playwright 实例。"""
    global _playwright, _ref_count
    if _playwright is not None:
        pw = _playwright
        _playwright = None
        _ref_count = 0
        try:
            await pw.stop()
            logger.info("Playwright 实例已强制关闭")
        except Exception as e:
            logger.warning("Playwright 强制关闭异常: %s", e)
