"""快手 Playwright 浏览器引擎

快手搜索 API 需要页面 JS 自动生成的 __NS_hxfalcon 安全 token，
curl_cffi/httpx 直发无法绕过（result=50 si4g）。

方案：用 Playwright 导航到搜索页，页面 JS 自动完成签名，
通过 page.on("response") 拦截搜索结果。

浏览器模式（已验证可行）：
  page.on("response") → /rest/v/search/feed → result=1, feeds=20
  page.on("response") → /rest/v/search/user → result=1, users=30
"""

from __future__ import annotations

import asyncio
import json
import logging
import random

logger = logging.getLogger("collector.kuaishou.browser")

_ENGINE: dict[str, object] = {
    "playwright": None,
    "browser": None,
    "context": None,
}

_ENGINE_LOCK = asyncio.Lock()

_STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh', 'en']});
Object.defineProperty(navigator, 'hardwareConcurrency', {get: () => 16});
Object.defineProperty(navigator, 'deviceMemory', {get: () => 8});

window.chrome = {
    runtime: {}, loadTimes: function(){}, csi: function(){},
    app: {}, webstore: {},
};

if (navigator.permissions) {
    const origQuery = navigator.permissions.query;
    navigator.permissions.query = function(p) {
        if (p && p.name === 'notifications') return Promise.resolve({state: 'prompt', onchange: null});
        return origQuery.call(this, p);
    };
}

delete navigator.__proto__.webdriver;
"""


def _parse_cookies(cookie_str: str) -> list[dict]:
    """Cookie 字符串 → Playwright add_cookies 格式"""
    pw_cookies = []
    for part in cookie_str.replace("; ", ";").split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            k, v = k.strip(), v.strip()
            if v and k:
                pw_cookies.append({"name": k, "value": v, "domain": ".kuaishou.com", "path": "/"})
    return pw_cookies


async def ensure_engine() -> bool:
    """全局 browser+context 单例"""
    if _ENGINE.get("browser") and _ENGINE.get("context"):
        try:
            await _ENGINE["context"].pages()
            return True
        except Exception:
            pass

    async with _ENGINE_LOCK:
        if _ENGINE.get("browser") and _ENGINE.get("context"):
            try:
                await _ENGINE["context"].pages()
                return True
            except Exception:
                pass

        # 回收旧资源
        for key in ("context", "browser", "playwright"):
            try:
                obj = _ENGINE.get(key)
                if obj:
                    if hasattr(obj, "close"):
                        await obj.close()
                    elif hasattr(obj, "stop"):
                        await obj.stop()
            except Exception:
                pass
            _ENGINE[key] = None

        try:
            from playwright.async_api import async_playwright
            pw = await async_playwright().start()
            _ENGINE["playwright"] = pw

            browser = await pw.chromium.launch(
                channel="chrome",
                headless=True,
                args=[
                    "--no-sandbox",
                    "--no-proxy-server",
                    "--proxy-server='direct://'",
                    "--proxy-bypass-list=*",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-features=IsolateOrigins,site-per-process",
                ],
            )
            _ENGINE["browser"] = browser

            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                viewport={"width": 1920, "height": 1080},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            _ENGINE["context"] = context
            await context.add_init_script(_STEALTH_INIT_SCRIPT)

            logger.info("快手浏览器引擎已就绪")
            return True
        except Exception as e:
            logger.error("快手浏览器引擎启动失败: %s", e, exc_info=True)
            return False


async def close_engine():
    """关闭引擎，释放资源"""
    async with _ENGINE_LOCK:
        for key in ("context", "browser", "playwright"):
            try:
                obj = _ENGINE.get(key)
                if obj:
                    if hasattr(obj, "close"):
                        await obj.close()
                    elif hasattr(obj, "stop"):
                        await obj.stop()
            except Exception:
                pass
            _ENGINE[key] = None


async def search_via_browser(keyword: str, cookie: str = "",
                             search_type: str = "feed") -> dict:
    """导航到快手搜索页，拦截页面的 API 响应来获取搜索结果。

    快手搜索页面加载后，JS 会自动：
      1. 生成 __NS_hxfalcon token（嵌入浏览器指纹）
      2. 将 token 附加到所有 XHR/fetch 请求
      3. 自动发起 search API 调用
    我们通过 page.on("response") 拦截这些响应。

    search_type:
      "feed" → /rest/v/search/feed（视频搜索）
      "user" → /rest/v/search/user（用户搜索）
    """
    ok = await ensure_engine()
    if not ok:
        raise RuntimeError("快手浏览器引擎不可用")

    context = _ENGINE["context"]
    page = await context.new_page()
    try:
        # 注入 Cookie
        if cookie:
            pw_cookies = _parse_cookies(cookie)
            if pw_cookies:
                try:
                    await context.add_cookies(pw_cookies)
                except Exception as e:
                    logger.warning("Cookie 注入失败: %s", e)

        # 拦截搜索结果
        result_data = {}
        result_event = asyncio.Event()

        async def on_response(response):
            url = response.url
            if search_type == "feed" and "/rest/v/search/feed" not in url:
                return
            if search_type == "user" and "/rest/v/search/user" not in url:
                return
            if not url.startswith("https://www.kuaishou.com/rest/v/search/"):
                return

            try:
                body = await response.json()
                if body.get("result") == 1:
                    result_data.update(body)
                    result_event.set()
            except Exception:
                pass

        page.on("response", on_response)

        from urllib.parse import quote
        search_url = f"https://www.kuaishou.com/search/{quote(keyword)}"
        await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)

        # 等待搜索结果（最多 15 秒）
        try:
            await asyncio.wait_for(result_event.wait(), timeout=15)
        except asyncio.TimeoutError:
            raise RuntimeError(f"快手搜索超时（15s），可能 Cookie 过期或风控")

        if not result_data:
            raise RuntimeError("快手搜索未获取到结果数据")

        return result_data

    finally:
        try:
            await page.close()
        except Exception:
            pass
