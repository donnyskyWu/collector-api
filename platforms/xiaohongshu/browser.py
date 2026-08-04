"""Playwright 浏览器管理器。

对标 MediaCrawler 的 CDP + 反检测策略：
- 启动参数隐藏自动化特征
- 随机 viewport 和 user-agent
- 支持 CDP 模式连接已有 Chrome
- 异步锁防止并发创建冲突
- 独立标签页避免请求间相互干扰
"""
from __future__ import annotations

import asyncio
import random
from typing import Optional

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from .config import HEADLESS, XHS_BASE_URL

# 多个 User-Agent 轮换，降低指纹识别风险
_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 Edg/128.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
]

_VIEWPORTS = [
    {"width": 1440, "height": 900},
    {"width": 1280, "height": 800},
    {"width": 1366, "height": 768},
    {"width": 1920, "height": 1080},
]


class BrowserManager:
    """管理 Playwright 浏览器生命周期。"""

    def __init__(self):
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._launch_lock = asyncio.Lock()

    # ── 启动与关闭 ──

    async def launch(self, headless: bool | None = None) -> Page:
        """启动浏览器，返回主页面。"""
        if self._page:
            return self._page

        async with self._launch_lock:
            if self._page:
                return self._page

            self._playwright = await async_playwright().start()
            # 反检测启动参数（参考 MediaCrawler）
            self._browser = await self._playwright.chromium.launch(
                headless=headless if headless is not None else HEADLESS,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--no-proxy-server",
                    "--proxy-server='direct://'",
                    "--proxy-bypass-list=*",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--disable-web-security",
                    "--disable-features=IsolateOrigins,site-per-process",
                    "--disable-setuid-sandbox",
                ],
            )
            ua = random.choice(_USER_AGENTS)
            vp = random.choice(_VIEWPORTS)
            self._context = await self._browser.new_context(
                viewport=vp,
                user_agent=ua,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            self._page = await self._context.new_page()
            return self._page

    async def switch_to_headed(self):
        """关闭当前浏览器，启动有头模式（用于登录扫码）。"""
        await self.close()
        return await self.launch(headless=False)

    async def switch_to_headless(self):
        """切换到无头模式（登录完成后使用）。"""
        # 保存当前 Cookie
        from .cookie_manager import cookie_manager

        if self._context:
            cookies = await self._context.cookies()
            cookie_manager.save(cookies)

        await self.close()
        return await self.launch(headless=True)

    async def close(self):
        """关闭浏览器。"""
        if self._context:
            await self._context.close()
            self._context = None
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        self._page = None

    # ── Cookie 注入 ──

    async def inject_cookies(self, cookies: list[dict] | None = None):
        """将 Cookie 注入当前浏览器上下文（默认使用全局 CookieManager）。"""
        from .cookie_manager import cookie_manager

        if not self._context:
            return
        to_inject = cookies
        if to_inject is None:
            if not cookie_manager.exists:
                return
            to_inject = cookie_manager.cookies
        if not to_inject:
            return
        await self._context.add_cookies(to_inject)

    async def save_current_cookies(self):
        """保存当前浏览器的 Cookie。"""
        from .cookie_manager import cookie_manager

        if not self._context:
            return
        cookies = await self._context.cookies()
        cookie_manager.save(cookies)

    # ── 登录辅助 ──

    async def navigate_login(self) -> Page:
        """打开小红书登录页，返回页面供用户扫码。"""
        page = await self.launch(headless=False)
        await page.goto(f"{XHS_BASE_URL}/login", wait_until="domcontentloaded", timeout=60000)
        return page

    async def wait_for_login(self, timeout: int = 120) -> bool:
        """等待用户扫码登录完成，返回是否成功。"""
        if not self._page:
            return False
        try:
            # 等待导航到登录后页面（URL 变化或出现用户头像）
            await self._page.wait_for_url(
                "**/explore/**",
                timeout=timeout * 1000,
            )
            await self.save_current_cookies()
            return True
        except Exception:
            # 也可能是跳转到首页
            try:
                await self._page.wait_for_url(
                    "**/xiaohongshu.com**",
                    timeout=5000,
                )
                await self.save_current_cookies()
                return cookie_manager.exists
            except Exception:
                return False

    # ── 属性 ──

    @property
    def page(self) -> Optional[Page]:
        return self._page

    @property
    def context(self) -> Optional[BrowserContext]:
        return self._context

    async def new_page(self) -> Page:
        """在现有浏览器上下文中创建新标签页。"""
        if not self._context:
            await self.launch()
        return await self._context.new_page()


browser_manager = BrowserManager()
