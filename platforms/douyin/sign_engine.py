"""抖音 Playwright 签名引擎（增强风控版）

核心变更：从「浏览器签名 + httpx 发请求」改为「浏览器内 fetch 发请求」。
关键区别：
  - X-Bogus 在浏览器生成后立即由浏览器自己发出 → 指纹完全一致
  - Cookie、TLS、IP、referer 全部由浏览器原生携带 → 零伪造痕迹
  - 通过 byted_acrawler.frontierSign 签名后 fetch，触发字节的完整签名链验证

用法:
    from .sign_engine import search_via_browser, close_engine

    data = await search_via_browser(keyword, offset, count, cookie)
    await close_engine()
"""

from __future__ import annotations

import asyncio
import json
import logging
import random

logger = logging.getLogger("collector.douyin.sign")

_ENGINE: dict[str, object] = {
    "playwright": None,
    "browser": None,
    "context": None,
}

_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]

_ENGINE_LOCK = asyncio.Lock()

# ── 增强级 stealth init script ────────────────────────────
_STEALTH_INIT_SCRIPT = """
// 覆盖 navigator.webdriver（核心检测点）
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});

// 覆盖 plugins（自动化浏览器长度为 0）
Object.defineProperty(navigator, 'plugins', {
    get: () => [1, 2, 3, 4, 5],
});

// 覆盖 languages
Object.defineProperty(navigator, 'languages', {
    get: () => ['zh-CN', 'zh', 'en'],
});

// 覆盖 chrome 对象（自动化浏览器没有）
window.chrome = {
    runtime: {},
    loadTimes: function(){},
    csi: function(){},
    app: {},
    webstore: {},
};

// 覆盖 permissions（自动化浏览器返回不同）
if (navigator.permissions) {
    const origQuery = navigator.permissions.query;
    navigator.permissions.query = function(p) {
        if (p && p.name === 'notifications') {
            return Promise.resolve({state: 'prompt', onchange: null});
        }
        return origQuery.call(this, p);
    };
}

// 覆盖 connection（自动化浏览器通常没有 rtt 等字段）
if (navigator.connection) {
    Object.defineProperty(navigator.connection, 'rtt', {get: () => 100});
    Object.defineProperty(navigator.connection, 'downlink', {get: () => 10});
    Object.defineProperty(navigator.connection, 'effectiveType', {get: () => '4g'});
}

// 覆盖 WebGL 指纹（部分自动化检测点）
try {
    const getExt = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function(...args) {
        const ctx = getExt.apply(this, args);
        if (ctx && args[0] === 'webgl') {
            const origGetExt = ctx.getExtension;
            ctx.getExtension = function(name) {
                const ext = origGetExt.call(this, name);
                return ext || {};
            };
        }
        return ctx;
    };
} catch(e) {}

// 覆盖 screen 属性
Object.defineProperty(screen, 'colorDepth', {get: () => 24});
Object.defineProperty(screen, 'pixelDepth', {get: () => 24});

// 硬件并发数
Object.defineProperty(navigator, 'hardwareConcurrency', {get: () => 16});
Object.defineProperty(navigator, 'deviceMemory', {get: () => 8});

// 覆盖 webdriver 删除（部分网站检测 delete navigator.webdriver）
delete navigator.__proto__.webdriver;

// 覆盖 Battery API
if (navigator.getBattery) {
    navigator.getBattery = function() {
        return Promise.resolve({
            charging: true,
            chargingTime: 0,
            dischargingTime: Infinity,
            level: 0.92,
            onchargingchange: null,
            onchargingtimechange: null,
            ondischargingtimechange: null,
            onlevelchange: null,
        });
    };
}
"""


async def ensure_engine() -> bool:
    """确保全局 browser+context 已就绪（首次启动，或失败重建）

    不提供 page——每次 search_via_browser 从 context 创建新 page。
    返回 True=引擎可用，False=启动失败。
    """
    if _ENGINE.get("browser") and _ENGINE.get("context"):
        try:
            ctx = _ENGINE["context"]
            ok = await ctx.pages()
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
        await _safe_close_browser()

        try:
            from app.core.playwright_pool import acquire
            pw = await acquire()
            _ENGINE["playwright"] = pw

            ua = random.choice(_USER_AGENTS)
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
                    "--disable-web-security",
                    "--disable-dev-shm-usage",
                    "--disable-infobars",
                ],
            )
            _ENGINE["browser"] = browser

            context = await browser.new_context(
                user_agent=ua,
                viewport={"width": 1920, "height": 1080},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                permissions=["notifications"],
                color_scheme="light",
            )
            _ENGINE["context"] = context
            await context.add_init_script(_STEALTH_INIT_SCRIPT)

            logger.info("抖音签名引擎已就绪 (channel=chrome headless)")
            return True
        except Exception as e:
            logger.error("签名引擎启动失败: %s", e, exc_info=True)
            await _safe_close_browser()
            return False


async def acquire_page(cookie: str = "") -> object:
    """创建新 page 并加载首页激活 JS 环境。

    每次调用新建 page，不重用。调用方必须在搜索完成后关闭 page。
    browser+context 全局复用。
    """
    ok = await ensure_engine()
    if not ok:
        raise RuntimeError("签名引擎不可用")

    context = _ENGINE["context"]
    page = await context.new_page()
    await context.add_init_script(_STEALTH_INIT_SCRIPT)

    if cookie:
        pw_cookies = _parse_cookies(cookie)
        if pw_cookies:
            try: await context.add_cookies(pw_cookies)
            except Exception as e: logger.warning("Cookie 注入: %s", e)

    try:
        await page.goto("https://www.douyin.com/",
                        wait_until="domcontentloaded", timeout=20000)
        await asyncio.sleep(0.5)
    except Exception as e:
        logger.warning("首页加载超时或失败，可能影响签名: %s", e)

    return page


def _parse_cookies(cookie_str: str) -> list[dict]:
    """将 Cookie 字符串解析为 Playwright add_cookies 格式"""
    pw_cookies = []
    for part in cookie_str.replace("; ", ";").split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            k_clean = k.strip()
            v_clean = v.strip()
            if v_clean and k_clean:
                pw_cookies.append({
                    "name": k_clean,
                    "value": v_clean,
                    "domain": ".douyin.com",
                    "path": "/",
                })
    return pw_cookies


async def _update_cookies(context, cookie: str):
    """更新浏览器 Cookie（仅覆盖，保留已有非冲突字段）"""
    try:
        pw_cookies = _parse_cookies(cookie)
        if pw_cookies:
            await context.add_cookies(pw_cookies)
    except Exception as e:
        logger.warning("Cookie 更新失败: %s", e)


async def search_via_browser(
    keyword: str, offset: int = 0, count: int = 10, cookie: str = "",
    search_channel: str = "aweme_video_web",
) -> dict:
    """在浏览器内通过 fetch 发搜索请求，返回解析后的 JSON 数据。

    复用全局 page（browser+context 只创建一次），不关闭 page。
    """
    page = await acquire_page(cookie)
    try:
        from urllib.parse import urlencode, quote

        params = {
            "aid": "6383",
            "device_platform": "webapp",
            "keyword": keyword,
            "offset": str(offset),
            "count": str(min(count, 20)),
            "search_source": "normal_search",
            "search_channel": search_channel,
            "list_type": "single",
        }

        query = urlencode(params)
        base_url = f"https://www.douyin.com/aweme/v1/web/general/search/stream/?{query}"
        referer = f"https://www.douyin.com/search/{quote(keyword)}"

        try:
            result = await asyncio.wait_for(page.evaluate(
                """
                async ([baseUrl, referer]) => {
                    try {
                        let signedUrl = baseUrl;
                        if (window.byted_acrawler && window.byted_acrawler.frontierSign) {
                            const sig = window.byted_acrawler.frontierSign(baseUrl);
                            if (sig && sig['X-Bogus']) {
                                const sep = baseUrl.includes('?') ? '&' : '?';
                                signedUrl = baseUrl + sep + 'X-Bogus=' + encodeURIComponent(sig['X-Bogus']);
                            }
                        }

                        const resp = await fetch(signedUrl, {
                            headers: {
                                'Accept': 'application/json, text/plain, */*',
                                'Accept-Language': 'zh-CN,zh;q=0.9',
                                'Referer': referer,
                            }
                        });
                        const text = await resp.text();

                        const objects = [];
                        let i = 0;
                        while (i < text.length) {
                            const start = text.indexOf('{', i);
                            if (start < 0) break;
                            let depth = 0;
                            let end = start;
                            for (let j = start; j < text.length; j++) {
                                if (text[j] === '{') depth++;
                                else if (text[j] === '}') {
                                    depth--;
                                    if (depth === 0) { end = j + 1; break; }
                                }
                            }
                            if (depth !== 0) break;
                            try {
                                objects.push(JSON.parse(text.substring(start, end)));
                            } catch(e) {}
                            i = end;
                        }

                        if (objects.length === 0) {
                            return {error: 'parse_empty', raw: text.substring(0, 500)};
                        }

                        const merged = {...objects[0]};
                        merged.data = [...(objects[0].data || [])];
                        for (let i = 1; i < objects.length; i++) {
                            if (objects[i].data) {
                                merged.data = merged.data.concat(objects[i].data);
                            }
                            if (objects[i].cursor) merged.cursor = objects[i].cursor;
                            if (objects[i].has_more) merged.has_more = objects[i].has_more;
                        }
                        return merged;
                    } catch(e) {
                        return {error: e.message, stack: e.stack ? e.stack.substring(0, 300) : ''};
                    }
                }
                """,
                [base_url, referer],
            ), timeout=25)
        except asyncio.TimeoutError:
            raise RuntimeError("浏览器搜索超时(25s)")

        if isinstance(result, dict) and "error" in result:
            raise RuntimeError(f"浏览器搜索失败: {result.get('error')}")

        nil_info = result.get("search_nil_info") or {}
        if nil_info.get("search_nil_type") == "verify_check":
            raise RuntimeError("抖音搜索被风控拦截（verify_check），请确认 Cookie 有效")

        sc = result.get("status_code")
        if sc != 0 and sc is not None:
            raise RuntimeError(f"搜索 API 错误: status_code={sc}")

        return result
    finally:
        try: await page.close()
        except: pass


async def _safe_close_browser():
    """安全关闭 browser+context（不持有锁时调用）"""
    if _ENGINE["context"]:
        try: await _ENGINE["context"].close()
        except: pass
        _ENGINE["context"] = None
    if _ENGINE["browser"]:
        try: await _ENGINE["browser"].close()
        except: pass
        _ENGINE["browser"] = None
    if _ENGINE["playwright"]:
        from app.core.playwright_pool import release
        _ENGINE["playwright"] = None
        try: await release()
        except: pass


async def close_engine():
    """关闭签名引擎，释放资源"""
    async with _ENGINE_LOCK:
        if _ENGINE["context"]:
            try:
                await _ENGINE["context"].close()
            except Exception:
                pass
            _ENGINE["context"] = None
        if _ENGINE["browser"]:
            try:
                await _ENGINE["browser"].close()
            except Exception:
                pass
            _ENGINE["browser"] = None
        if _ENGINE["playwright"]:
            from app.core.playwright_pool import release
            _ENGINE["playwright"] = None
            try: await release()
            except: pass


