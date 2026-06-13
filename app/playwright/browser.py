from __future__ import annotations
import asyncio
import logging

logger = logging.getLogger("collector.playwright")


class PlaywrightManager:
    """单Chromium + 按需context + 懒加载 + 崩溃自愈"""

    def __init__(self):
        self._browser = None
        self._playwright = None
        self._lock = asyncio.Lock()

    async def ensure_browser(self):
        """懒加载: 首个请求才启动浏览器"""
        if self._browser is not None:
            return self._browser
        async with self._lock:
            if self._browser is not None:
                return self._browser
            try:
                from playwright.async_api import async_playwright
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
                )
                logger.info("Playwright 浏览器已启动")
            except Exception:
                logger.exception("浏览器启动失败")
                raise
            return self._browser

    async def new_context(self, cookie_str: str = "", **kwargs):
        """按需创建带cookie的隔离context"""
        browser = await self.ensure_browser()
        context = await browser.new_context(**kwargs)
        if cookie_str:
            await self._inject_cookies(context, cookie_str)
        return context

    async def _inject_cookies(self, context, cookie_str: str):
        cookies = []
        for part in cookie_str.replace("; ", ";").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                cookies.append({"name": k.strip(), "value": v.strip(), "domain": "", "path": "/"})
        if cookies:
            await context.add_cookies(cookies)

    async def close_context(self, context):
        """用后销毁, 防止泄漏"""
        try:
            await context.close()
        except Exception:
            pass

    async def close(self):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        logger.info("Playwright 已关闭")


_pw_manager: PlaywrightManager | None = None


def get_pw_manager() -> PlaywrightManager:
    global _pw_manager
    if _pw_manager is None:
        _pw_manager = PlaywrightManager()
    return _pw_manager
