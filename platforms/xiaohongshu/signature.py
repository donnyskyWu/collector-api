"""XHS 签名生成器：Python → Node.js 子进程 → Spider_XHS JS 签名。

设计思路（从第一性原理）：
1. Spider_XHS 的签名算法是经大量验证的、可工作的方案
2. 其核心是在 Node.js 环境中运行 obfuscated JS 生成 x-s/x-t/x-s-common
3. Python 调用 Node.js 子进程执行 JS，通过 stdin/stdout JSON 行协议通信
4. Node.js 不可用时自动降级为 Playwright 浏览器执行 JS
5. 浏览器仅作为 JS 运行时，不做导航/拦截

架构：
  signature.py (Python)
    ├─ NodeJsEngine  (主路径)  → subprocess node sign_worker.js
    └─ PlaywrightEngine (降级) → page.evaluate() 执行 Spider_XHS JS
"""
from __future__ import annotations

import asyncio
import json
import math
import random
import time
from pathlib import Path
from typing import Optional

# ── 路径 ──

# Spider_XHS 静态 JS 目录
_SPIDER_XHS_STATIC = (
    Path(__file__).resolve().parent.parent.parent
    / "libs" / "Spider_XHS-master" / "static"
)
_SIGN_WORKER = _SPIDER_XHS_STATIC / "sign_worker.js"

# Spider_XHS node_modules
_NODE_MODULES = _SPIDER_XHS_STATIC.parent / "node_modules"

# CDN crypto-js（Playwright 降级方案需要）
_CRYPTO_JS_CDN = (
    "https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.2.0/crypto-js.min.js"
)

# ── Python 侧辅助函数 ──

_BASE36_CHARS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _int_to_base36(value: int) -> str:
    if value == 0:
        return "0"
    result = ""
    while value:
        value, remainder = divmod(value, 36)
        result = _BASE36_CHARS[remainder] + result
    return result


def _random_hex(length: int = 16) -> str:
    return "".join(random.choice("abcdef0123456789") for _ in range(length))


def generate_search_request_id() -> str:
    ts = int(time.time() * 1000)
    rp = math.ceil(0x7ffffffe * random.random())
    return f"{rp}-{ts}"


# ── 引擎基类 ──


class SignatureEngine:
    """签名引擎基类。"""

    async def generate_headers(
        self, api: str, data: str = "", a1: str = "", method: str = "POST"
    ) -> dict | None:
        raise NotImplementedError

    async def close(self):
        raise NotImplementedError


# ── 引擎 A：Node.js 子进程 ──


class NodeJsEngine(SignatureEngine):
    """通过 Node.js 子进程执行 Spider_XHS JS 生成签名。

    启动一个常驻 Node.js 进程，通过 stdin/stdout JSON 行通信。
    进程崩溃时自动重启。
    """

    def __init__(self):
        self._process: Optional[asyncio.subprocess.Process] = None
        self._lock = asyncio.Lock()

    async def _ensure_process(self):
        if self._process and self._process.returncode is None:
            return

        if not _SIGN_WORKER.exists():
            raise RuntimeError(f"sign_worker.js not found: {_SIGN_WORKER}")

        # 查找 node
        node_path = await self._find_node()
        if not node_path:
            raise RuntimeError("Node.js not found")

        # 继承父进程环境变量 + NODE_PATH 指向 Spider_XHS 的 node_modules
        env = dict(__import__("os").environ)
        if _NODE_MODULES.exists():
            env["NODE_PATH"] = str(_NODE_MODULES)

        self._process = await asyncio.create_subprocess_exec(
            node_path,
            str(_SIGN_WORKER),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=str(_SPIDER_XHS_STATIC.parent),  # 使得 require('crypto-js') 可解析
        )

    async def _find_node(self) -> str | None:
        """在 PATH 中查找 node 可执行文件。"""
        import shutil
        node = shutil.which("node")
        if node:
            return node
        for p in [
            "/usr/local/bin/node",
            "/opt/homebrew/bin/node",
            str(Path.home() / ".nvm/versions/node" / "*" / "bin" / "node"),
        ]:
            if "*" in p:
                from glob import glob
                matches = glob(p)
                if matches:
                    return matches[0]
            elif Path(p).exists():
                return p
        return None

    async def generate_headers(
        self, api: str, data: str = "", a1: str = "", method: str = "POST"
    ) -> dict | None:
        async with self._lock:
            try:
                await self._ensure_process()
            except RuntimeError:
                return None  # Node.js 不可用

            request = {
                "api": api,
                "data": data,
                "a1": a1,
                "method": method,
            }

            try:
                # 发送请求
                self._process.stdin.write(
                    (json.dumps(request, separators=(",", ":")) + "\n").encode()
                )
                await self._process.stdin.drain()

                # 读取响应 - 循环跳过非 JSON 行（如 JS 启动时的调试输出）
                result = None
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    remaining = deadline - time.monotonic()
                    line = await asyncio.wait_for(
                        self._process.stdout.readline(),
                        timeout=max(remaining, 0.1),
                    )
                    raw = line.decode().strip()
                    if not raw:
                        continue
                    try:
                        result = json.loads(raw)
                        break
                    except json.JSONDecodeError:
                        continue

                if result is None or "error" in result:
                    return None

                return {
                    "xs": result["xs"],
                    "xt": str(result["xt"]),
                    "xs_common": result["xs_common"],
                    "xray_traceid": result.get("xray_traceid", ""),
                    "x_rap_param": result.get("x_rap_param", ""),
                }
            except (asyncio.TimeoutError, json.JSONDecodeError, KeyError):
                await self._kill_process()
                return None
            except Exception:
                await self._kill_process()
                return None

    async def _kill_process(self):
        if self._process and self._process.returncode is None:
            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=3.0)
            except Exception:
                if self._process and self._process.returncode is None:
                    self._process.kill()
        self._process = None

    async def close(self):
        await self._kill_process()


# ── 引擎 B：Playwright 浏览器执行 JS（降级） ──


class PlaywrightEngine(SignatureEngine):
    """通过 Playwright 隐藏页面执行 Spider_XHS JS 生成签名。

    当 Node.js 不可用时作为降级方案。
    """

    def __init__(self):
        self._page = None
        self._browser_ua: str = ""
        self._ready = False

    async def ensure_ready(self):
        if self._ready:
            return

        from .browser import browser_manager

        if not browser_manager.context:
            await browser_manager.launch()
        self._page = await browser_manager.context.new_page()
        await self._page.goto("about:blank", wait_until="domcontentloaded")

        # 1. 加载 crypto-js
        await self._page.evaluate(
            """(cdnUrl) => new Promise((resolve, reject) => {
                var s = document.createElement('script');
                s.src = cdnUrl;
                s.onload = resolve;
                s.onerror = reject;
                document.head.appendChild(s);
            })""",
            _CRYPTO_JS_CDN,
        )

        # 2. Node.js 兼容层
        await self._page.evaluate("""
            globalThis.global = globalThis;
            globalThis.module = {};
            globalThis.require = function(name) {
                if (name === 'crypto-js') return CryptoJS;
                throw new Error('Module not found: ' + name);
            };
            globalThis.require.main = globalThis.module;
        """)

        # 3. 加载 Spider_XHS JS
        js_path = _SPIDER_XHS_STATIC / "xhs_main_260411.js"
        js_code = js_path.read_text(encoding="utf-8")
        await self._page.evaluate(js_code)

        # 4. 浏览器 UA
        self._browser_ua = await self._page.evaluate("navigator.userAgent")
        self._ready = True

    async def generate_headers(
        self, api: str, data: str = "", a1: str = "", method: str = "POST"
    ) -> dict | None:
        try:
            await self.ensure_ready()
        except Exception:
            return None

        try:
            result = await self._page.evaluate(
                """(api, data, a1, method) => {
                    return get_request_headers_params(api, data, a1, method);
                }""",
                api,
                data,
                a1,
                method,
            )

            xs = result["xs"]
            xt = str(result["xt"])
            xs_common = result["xs_common"]

            # xray
            ray_id = ""
            try:
                xray_js = (_SPIDER_XHS_STATIC / "xhs_xray.js").read_text(encoding="utf-8")
                ray_id = str(await self._page.evaluate(xray_js + "\\ntraceId();"))
            except Exception:
                pass

            # x-rap-param
            x_rap_param = ""
            try:
                rap_js = (_SPIDER_XHS_STATIC / "xhs_rap.js").read_text(encoding="utf-8")
                x_rap_param = str(await self._page.evaluate(
                    rap_js + "\\ngenerate_x_rap_param(arguments[0], arguments[1] || '', null);",
                    api,
                    data,
                ))
            except Exception:
                pass

            return {
                "xs": xs,
                "xt": xt,
                "xs_common": xs_common,
                "xray_traceid": ray_id,
                "x_rap_param": x_rap_param,
            }
        except Exception:
            return None

    async def close(self):
        if self._page and not self._page.is_closed():
            await self._page.close()
        self._ready = False


# ── 请求头构建 ──


def _build_headers(engine_result: dict | None, browser_ua: str = "") -> dict | None:
    """将引擎签名结果组装为 HTTP 请求头。"""
    if not engine_result:
        return None

    ua = browser_ua or (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )

    headers = {
        "authority": "edith.xiaohongshu.com",
        "accept": "application/json, text/plain, */*",
        "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
        "cache-control": "no-cache",
        "content-type": "application/json;charset=UTF-8",
        "origin": "https://www.xiaohongshu.com",
        "pragma": "no-cache",
        "referer": "https://www.xiaohongshu.com/",
        "sec-ch-ua": '"Not A(Brand";v="99", "Microsoft Edge";v="121", "Chromium";v="121"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-site",
        "user-agent": ua,
        "x-s": engine_result["xs"],
        "x-t": engine_result["xt"],
        "x-s-common": engine_result["xs_common"],
        "x-b3-traceid": _random_hex(16),
        "x-xray-traceid": engine_result.get("xray_traceid", "") or _random_hex(32),
        "x-mns": "unload",
    }
    # x-rap-param：部分 POST 端点需要
    rap = engine_result.get("x_rap_param", "")
    if rap:
        headers["x-rap-param"] = rap
    return headers


# ── 签名生成器（入口） ──


class SignatureGenerator:
    """签名生成器入口。

    优先使用 Node.js 子进程执行 Spider_XHS JS（快速、稳定）。
    自动检测 Node.js 是否可用，不可用时降级为 Playwright 浏览器执行。
    两种引擎共享同一接口，对上层透明。
    """

    def __init__(self):
        self._node: Optional[NodeJsEngine] = None
        self._playwright: Optional[PlaywrightEngine] = None
        self._node_available: Optional[bool] = None  # None=未检测
        self._browser_ua: str = ""

    async def generate_headers(
        self, api: str, data: str = "", a1: str = "", method: str = "POST"
    ) -> dict | None:
        """生成请求头。优先 Node.js，降级 Playwright。"""
        import shutil

        # ── 路径 A：Node.js 子进程（快速、无浏览器开销） ──
        if self._node_available is not False:
            if self._node_available is None:
                # 首次检测：只在 PATH 中查找 node，不启动进程
                self._node_available = shutil.which("node") is not None
                if self._node_available:
                    self._node = NodeJsEngine()

            if self._node_available:
                result = await self._node.generate_headers(api, data, a1, method)
                if result:
                    return _build_headers(result)
                # Node 子进程可能因热重载/超时损坏：重启后再试一次，避免永久失效
                if self._node:
                    await self._node.close()
                    self._node = NodeJsEngine()
                result = await self._node.generate_headers(api, data, a1, method)
                if result:
                    return _build_headers(result)

        # ── 路径 B：Playwright 浏览器执行 JS（降级方案） ──
        if self._playwright is None:
            self._playwright = PlaywrightEngine()

        result = await self._playwright.generate_headers(api, data, a1, method)
        if result:
            ua = getattr(self._playwright, "_browser_ua", "")
            return _build_headers(result, ua)

        return None

    async def close(self):
        if self._node:
            await self._node.close()
        if self._playwright:
            await self._playwright.close()


# ── 全局单例 ──

signature_generator = SignatureGenerator()
