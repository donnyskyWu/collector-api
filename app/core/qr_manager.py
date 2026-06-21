"""QR 登录会话管理器

支持两种模式：
1. browser — Playwright 截取 QR 元素 → 轮询登录成功
2. api     — 调用 API 获取 QR URL → 本地生成 QR → 轮询 API
"""

from __future__ import annotations
import asyncio
import base64
import io
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .qr_strategies import GENERIC_QR_SELECTORS, STRATEGIES, QrLoginStrategy

logger = logging.getLogger("collector.qr")

SESSION_TTL_SECONDS = 300
CLEANUP_INTERVAL = 30
DEFAULT_MAX_SESSIONS = 5


@dataclass
class QrLoginSession:
    session_id: str
    platform: str
    strategy: QrLoginStrategy
    qrcode_base64: str
    qr_method: str
    created_at: float = field(default_factory=time.monotonic)
    status: str = "pending"

    # browser 模式
    _browser: Any = field(default=None, repr=False)
    _context: Any = field(default=None, repr=False)
    _page: Any = field(default=None, repr=False)

    # api 模式
    _api_key: str = ""
    _poll_url: str = ""
    _http_client: httpx.AsyncClient | None = field(default=None, repr=False)
    _api_cookies: dict = field(default_factory=dict)

    def is_expired(self) -> bool:
        # 优先用策略配置的 qr_ttl_seconds（更精确匹配平台实际过期时间）
        ttl = getattr(self.strategy, "qr_ttl_seconds", None) or SESSION_TTL_SECONDS
        return time.monotonic() - self.created_at > ttl


class QrLoginManager:

    def __init__(self, max_sessions: int | None = None):
        # 从 settings 读默认;0=无限制
        if max_sessions is None:
            from app.config import settings
            max_sessions = settings.QR_MAX_SESSIONS or 1000
        self._max = max_sessions
        self._sessions: dict[str, QrLoginSession] = {}
        self._lock = asyncio.Lock()
        # 启动并发信号量 (限制同时拉起 Playwright 的数量)
        from app.config import settings
        self._start_semaphore = asyncio.Semaphore(settings.QR_MAX_CONCURRENT_START or 10)
        self._cleanup_task: asyncio.Task | None = None
        self._pending_retry_task: asyncio.Task | None = None
        self._playwright: Any = None
        self._pw_ready = False
        self._pending_destroys: set[asyncio.Task] = set()  # 跟踪销毁任务防 GC

    # ── 公共 API ──────────────────────────────────────────

    async def start(self, platform: str) -> dict:
        strategy = STRATEGIES.get(platform)
        if not strategy:
            raise ValueError(f"不支持的平台: {platform}。已支持: {list(STRATEGIES)}")

        # 拆分锁：先做配额检查与占位（快），锁外做慢初始化
        placeholder_id = None
        async with self._lock:
            # 清理过期 session
            now = time.monotonic()
            for sid in list(self._sessions):
                s = self._sessions[sid]
                ttl = getattr(s.strategy, "qr_ttl_seconds", None) or SESSION_TTL_SECONDS
                if now - s.created_at > ttl:
                    self._sessions.pop(sid, None)
            # 检查配额
            if len(self._sessions) >= self._max:
                # P2-7: 排队等待 (最多 30s), 不直接抛 500
                waited = 0.0
                while len(self._sessions) >= self._max and waited < 30.0:
                    await asyncio.sleep(0.5)
                    waited += 0.5
                if len(self._sessions) >= self._max:
                    raise RuntimeError(
                        f"QR 会话已满 (max={self._max}, 等待 {waited:.1f}s 后仍无空位)"
                    )
            # 先占位
            placeholder_id = uuid.uuid4().hex
            placeholder = QrLoginSession(
                session_id=placeholder_id, platform=platform, strategy=strategy,
                qrcode_base64="", qr_method="creating",
            )
            self._sessions[placeholder_id] = placeholder

        # 锁外做慢初始化 (Playwright launch 5-15s, 不阻塞其他操作)
        # 用信号量限制同时启动数,防止 200 号并发启动时 OOM
        try:
            async with self._start_semaphore:
                if strategy.mode == "api":
                    new_session = await self._create_api_session(strategy)
                else:
                    new_session = await self._create_browser_session(strategy)
            # 复用占位的 id 与 created_at (保持 TTL 计算一致)
            new_session.session_id = placeholder_id
            new_session.created_at = placeholder.created_at
            async with self._lock:
                if self._sessions.get(placeholder_id) is placeholder:
                    # 用真实 session 替换占位
                    self._sessions[placeholder_id] = new_session
                    session = new_session
                else:
                    # 占位被 cancel 了
                    session = None
            if session is None:
                await self._destroy_session(new_session)
                return {"status": "expired", "message": "会话已被取消", "code": "EXPIRED"}
        except Exception:
            # 初始化失败：清理占位
            async with self._lock:
                self._sessions.pop(placeholder_id, None)
            raise

        # 记录指标
        try:
            from app.core.metrics import inc_qr_created, observe_qr_duration
            inc_qr_created(platform, strategy.mode)
            elapsed = time.monotonic() - placeholder.created_at
            observe_qr_duration(platform, "created", elapsed)
        except Exception:
            pass

        # expires_in 用策略的 qr_ttl_seconds（更精确匹配平台）
        ttl = getattr(strategy, "qr_ttl_seconds", None) or SESSION_TTL_SECONDS
        return {
            "session_id": session.session_id,
            "platform": platform,
            "mode": strategy.mode,
            "qrcode_base64": session.qrcode_base64,
            "qr_method": session.qr_method,
            "expires_in": ttl,
            "status": "pending",
        }

    async def poll(self, session_id: str) -> dict:
        # 锁内快路径：只读 session 引用和状态
        async with self._lock:
            session = self._sessions.get(session_id)
            if not session:
                return {"status": "expired", "message": "会话不存在或已过期", "code": "EXPIRED"}
            if session.is_expired():
                # 标记过期 + 调度销毁 (锁外)
                session.status = "expired"
            elif session.status == "confirmed":
                return self._confirmed_response(session)
            elif session.status == "expired":
                return {"status": "expired", "message": "二维码已过期", "code": "EXPIRED"}

        # 锁外慢路径：检查登录状态
        if session.status == "expired":
            await self._safe_remove(session_id)
            return {"status": "expired", "message": "二维码已过期，请重新获取", "code": "EXPIRED"}

        try:
            checker = (self._check_api_login if session.strategy.mode == "api"
                       else self._check_browser_login)
            status, result = await checker(session)
        except Exception as exc:
            # 异常：仅记日志，不吞掉。返回 expired 让客户端重试
            logger.warning("QR poll error session=%s: %s", session_id[:8], type(exc).__name__)
            return {"status": "pending", "message": f"检查登录状态时异常: {type(exc).__name__}"}

        if status == "confirmed":
            # 重新校验 session 仍在 dict 中（防止 cancel 销毁后还写状态）
            async with self._lock:
                if self._sessions.get(session_id) is not session:
                    return {"status": "expired", "code": "EXPIRED"}
                if session.status != "confirmed":
                    session._credential = result.get("credential", {})
                    session._identity = result.get("identity", {})
                    session.status = "confirmed"
            self._save_to_registry(session)
            # 触发 webhook 通知
            try:
                from app.core.webhook import get_dispatcher
                import asyncio
                aid = getattr(session, "_account_id", "")
                if aid and aid != "pending":
                    asyncio.create_task(get_dispatcher().notify(
                        "qr.confirmed",
                        account_id=aid,
                        platform=session.platform,
                        session_id=session_id,
                    ))
            except Exception: pass
            return self._confirmed_response(session)

        if status == "expired":
            async with self._lock:
                if self._sessions.get(session_id) is session:
                    session.status = "expired"
            await self._safe_remove(session_id)
            return {"status": "expired", "message": "平台已使二维码失效，请重新获取", "code": "EXPIRED"}

        scanned = await self._check_scanned(session)
        if scanned:
            return {"status": "scanned", "message": "已扫码，请在手机上确认"}

        return {"status": "pending", "message": "等待扫码中"}

    async def _safe_remove(self, session_id: str) -> None:
        """从 dict 移除 + 销毁资源, 失败仅日志"""
        async with self._lock:
            session = self._sessions.pop(session_id, None)
        if session:
            try:
                await self._destroy_session(session)
            except Exception as exc:
                logger.warning("销毁 session 失败 %s: %s", session_id[:8], exc)

    async def cancel(self, session_id: str) -> bool:
        session = None
        async with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is None:
            return False
        # 标记取消, 防止 poll 在销毁期间写入
        session.status = "cancelled"
        try:
            await self._destroy_session(session)
        except Exception as exc:
            logger.warning("销毁 session 失败 %s: %s", session_id[:8], exc)
        return True

    async def list_sessions(self) -> list[dict]:
        async with self._lock:
            sessions = list(self._sessions.values())
        # 在锁外格式化（避免锁内 await）
        now = time.monotonic()
        return [{
            "session_id": s.session_id, "platform": s.platform,
            "mode": s.strategy.mode, "status": s.status,
            "qr_method": s.qr_method,
            "age_seconds": int(now - s.created_at),
            "expired": s.is_expired(),
        } for s in sessions]

    # ── 生命周期 ──────────────────────────────────────────

    async def start_cleanup(self):
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup_loop(), name="qr-cleanup")
            logger.info("QR 清理任务已启动 (TTL=%ds)", SESSION_TTL_SECONDS)
        if self._pending_retry_task is None:
            self._pending_retry_task = asyncio.create_task(
                self._retry_pending_credentials(), name="qr-pending-retry"
            )
            logger.info("Pending credential 重试任务已启动")

    async def stop(self):
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try: await self._cleanup_task
            except asyncio.CancelledError: pass
        if self._pending_retry_task:
            self._pending_retry_task.cancel()
            try: await self._pending_retry_task
            except asyncio.CancelledError: pass
        async with self._lock:
            for sid in list(self._sessions):
                await self._destroy_session(self._sessions.pop(sid))
        if self._playwright:
            try: await self._playwright.stop()
            except Exception: pass
            self._playwright = None
            self._pw_ready = False
        logger.info("QR 管理器已停止")

    # ═══════════════════════════════════════════════════════
    #  API 模式 — 无需浏览器
    # ═══════════════════════════════════════════════════════

    async def _create_api_session(self, strat: QrLoginStrategy) -> QrLoginSession:
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) AppleWebKit/537.36",
            "Referer": "https://www.bilibili.com/",
            "Origin": "https://www.bilibili.com",
        }
        client = httpx.AsyncClient(timeout=15, follow_redirects=True, headers=headers)
        try:
            resp = await client.get(strat.api_generate_url, params=strat.api_generate_params)
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(f"B站 API 返回错误: {data.get('message', data)}")

            body = data.get("data", data)
            qr_url = body[strat.api_qrcode_field]
            api_key = body[strat.api_key_field]

            # 用 qrcode 库生成二维码图片
            import qrcode as qrlib
            img = qrlib.make(qr_url)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            qr_base64 = base64.b64encode(buf.getvalue()).decode()

            session_id = uuid.uuid4().hex
            return QrLoginSession(
                session_id=session_id, platform=strat.platform, strategy=strat,
                qrcode_base64=qr_base64, qr_method="api_generated",
                _api_key=api_key, _http_client=client,
            )
        except Exception:
            await client.aclose()
            raise

    async def _check_api_login(self, session: QrLoginSession) -> tuple[str, dict]:
        """返回值: ("pending" | "confirmed" | "expired", data)"""
        strat = session.strategy
        client = session._http_client
        codes = strat.api_poll_codes

        resp = await client.get(strat.api_poll_url, params={"qrcode_key": session._api_key})
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            return "pending", {}

        poll_code = data.get("data", {}).get("code", -1)
        if poll_code == codes.get("confirmed"):
            cookies = {}
            for cookie in client.cookies.jar:
                if any(d in cookie.domain for d in strat.cookie_domains):
                    cookies[cookie.name] = cookie.value
            cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
            return "confirmed", {
                "credential": {"cookie": cookie_str},
                "identity": {},
                "nickname": f"{strat.platform}用户",
            }
        if poll_code == codes.get("expired"):
            # B站 API 返回 code=86038 表示 QR 已过期
            return "expired", {"poll_code": poll_code}
        return "pending", {}

    # ═══════════════════════════════════════════════════════
    #  Browser 模式 — Playwright 截取 QR
    # ═══════════════════════════════════════════════════════

    async def _create_browser_session(self, strat: QrLoginStrategy) -> QrLoginSession:
        await self._ensure_pw()

        # headless 模式: 默认 True，强 anti-bot 平台可设 use_headless=False
        headless = getattr(strat, "use_headless", True)
        launch_kwargs: dict = {
            "headless": headless,
            "args": [
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
                "--disable-web-security",
                "--disable-dev-shm-usage",
                "--disable-infobars",
                "--window-size=1280,800",
                "--start-maximized",
            ],
        }
        # 优先从 settings 读 Chrome 路径 (跨平台)
        from app.config import settings
        chrome_bin = settings.CHROME_EXECUTABLE_PATH or ""
        # 没配置时尝试 Mac 默认路径,失败则用 channel
        if not chrome_bin:
            mac_default = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            if Path(mac_default).exists():
                chrome_bin = mac_default
        if chrome_bin and Path(chrome_bin).exists():
            launch_kwargs["executable_path"] = chrome_bin
        else:
            launch_kwargs["channel"] = "chrome"
        browser = None
        context = None
        page = None
        try:
            browser = await self._playwright.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800}, locale="zh-CN",
                timezone_id="Asia/Shanghai",
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()
            # playwright-stealth: 一次性注入全套反检测脚本 (v2.0+ 用 Stealth().apply_stealth_async)
            try:
                from playwright_stealth import Stealth
                await Stealth().apply_stealth_async(context)
            except Exception:
                # 老版本兼容
                try:
                    from playwright_stealth import stealth_async
                    await stealth_async(page)
                except Exception:
                    pass
            # 手动补充几项 (stealth 未覆盖的部分)
            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
                Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh','en']});
                window.chrome = {runtime: {}, loadTimes: function(){}, csi: function(){}};
                delete navigator.__proto__.webdriver;
            """)

            await page.goto(strat.login_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(strat.wait_after_load)

            if strat.pre_click_selector:
                try:
                    btn = page.locator(strat.pre_click_selector).first
                    if await btn.count() > 0:
                        await btn.click()
                        await asyncio.sleep(2)
                except Exception:
                    pass

            qr_base64, qr_method = await self._capture_qr(page, strat)

            return QrLoginSession(
                session_id=uuid.uuid4().hex, platform=strat.platform,
                strategy=strat, qrcode_base64=qr_base64, qr_method=qr_method,
                _browser=browser, _context=context, _page=page,
            )
        except Exception:
            # 中途失败：手动清理资源
            if page:
                try: await page.close()
                except: pass
            if context:
                try: await context.close()
                except: pass
            if browser:
                try: await browser.close()
                except: pass
            raise

    async def _capture_qr(self, page, strat: QrLoginStrategy) -> tuple[str, str]:
        for selector in strat.qr_selectors:
            try:
                el = page.locator(selector).first
                if await el.count() > 0:
                    box = await el.bounding_box()
                    if box and box["width"] * box["height"] > 2500:
                        buf = await el.screenshot(type="png")
                        return base64.b64encode(buf).decode(), f"platform:{selector}"
            except Exception:
                continue

        for selector in GENERIC_QR_SELECTORS:
            try:
                el = page.locator(selector).first
                if await el.count() > 0:
                    box = await el.bounding_box()
                    if box and box["width"] * box["height"] > 2500:
                        buf = await el.screenshot(type="png")
                        return base64.b64encode(buf).decode(), f"generic:{selector}"
            except Exception:
                continue

        for tag in ["img", "div", "canvas"]:
            try:
                # 跨 frame 查找 (视频号把 QR 放在 iframe 里)
                candidates = []
                frames = [page] + list(page.frames)
                for frame in frames:
                    els = frame.locator(tag)
                    try:
                        count = await els.count()
                    except Exception:
                        continue
                    for i in range(min(count, 50)):
                        el = els.nth(i)
                        try:
                            box = await el.bounding_box()
                        except Exception:
                            continue
                        if box and 100 <= box["width"] <= 350 and 100 <= box["height"] <= 350:
                            # 排除 logo/icon (太扁或太小)
                            if abs(box["width"] - box["height"]) < 30:  # 接近正方形
                                candidates.append((box["width"] * box["height"], el, frame, box))

                if candidates:
                    # 取面积最大的
                    candidates.sort(key=lambda x: -x[0])
                    area, el, frame, box = candidates[0]
                    buf = await el.screenshot(type="png")
                    return base64.b64encode(buf).decode(), f"largest_{tag}_frame"
            except Exception:
                continue

        buf = await page.screenshot(type="png", full_page=False)
        return base64.b64encode(buf).decode(), "full_page_fallback"

    async def _check_browser_login(self, session: QrLoginSession) -> tuple[str, dict]:
        """返回值: ("pending" | "confirmed" | "expired", data)"""
        page = session._page
        strat = session.strategy

        if strat.success_detector == "url_contains":
            if strat.success_value in page.url:
                cred = await self._extract_credential(session)
                ident = await self._extract_identity(session)
                return "confirmed", {"credential": cred, "identity": ident}
        elif strat.success_detector == "cookie_exists":
            cookies = await session._context.cookies()
            names = [c["name"] for c in cookies]
            if strat.success_value in names:
                cred = await self._extract_credential(session)
                ident = await self._extract_identity(session)
                return "confirmed", {"credential": cred, "identity": ident}
        return "pending", {}

    async def _check_scanned(self, session: QrLoginSession) -> bool:
        strat = session.strategy
        if session.strategy.mode == "api":
            return False
        # 防御: page 可能已被销毁 (与 cancel 竞态)
        try:
            url = session._page.url.lower()
        except Exception:
            return False
        if strat.platform in ("wechat_mp", "wechat_channels"):
            return "scan" in url or "confirm" in url
        if strat.platform == "kuaishou":
            try:
                el = session._page.locator(".qrcode-status").first
                if await el.count() > 0:
                    t = await el.inner_text()
                    return "成功" in t or "已扫" in t
            except Exception:
                pass
        return False

    async def _extract_credential(self, session: QrLoginSession) -> dict:
        cookies = await session._context.cookies()
        strat = session.strategy
        relevant = [c for c in cookies if any(d in c.get("domain", "")
                    for d in strat.cookie_domains)] if strat.cookie_domains else cookies
        # 过滤 HTTP 头部注入风险: 拒绝包含 CRLF/控制字符的 cookie
        safe_relevant = []
        for c in relevant:
            name = str(c.get("name", ""))
            value = str(c.get("value", ""))
            if not name or not value:
                continue
            if any(ch in name + value for ch in ("\r", "\n", "\0")):
                logger.warning("跳过含 CRLF 的可疑 cookie: %s", name[:30])
                continue
            safe_relevant.append(c)
        cookie_str = "; ".join(f"{c['name']}={c['value']}" for c in safe_relevant)
        credential = {"cookie": cookie_str}
        for field, extractor in strat.extra_fields.items():
            if extractor == "url_token_param":
                url = session._page.url
                if "token=" in url:
                    # 用 parse_qs 替代 split 解析,更鲁棒
                    from urllib.parse import urlparse, parse_qs
                    qs = parse_qs(urlparse(url).query)
                    token_val = qs.get("token", [""])[0]
                    # token 不应包含控制字符
                    if token_val and all(ch not in token_val for ch in ("\r", "\n", "\0")):
                        credential[field] = token_val
        return credential

    async def _extract_identity(self, session: QrLoginSession) -> dict:
        for sel in ["#js_name", ".nickname", ".user-name", "[class*='nickname']", "title"]:
            try:
                el = session._page.locator(sel).first
                if await el.count() > 0:
                    t = (await el.inner_text()).strip()
                    if t and len(t) < 100:
                        return {"nickname": t}
            except Exception:
                continue
        return {}

    # ── 内部辅助 ──────────────────────────────────────────

    async def _ensure_pw(self):
        if not self._pw_ready:
            from playwright.async_api import async_playwright
            self._playwright = await async_playwright().start()
            self._pw_ready = True

    def _confirmed_response(self, session: QrLoginSession) -> dict:
        return {
            "status": "confirmed",
            "account_id": getattr(session, "_account_id", ""),
            "platform": session.platform,
            "credential": getattr(session, "_credential", {}),
            "identity": getattr(session, "_identity", {}),
        }

    def _save_to_registry(self, session: QrLoginSession):
        """扫码成功后入库。失败时暂存 credential 到 pending 文件, 后台任务重试。
        这是 P0 修复 - 防止"扫码成功但账号消失"数据丢失事故。
        """
        from app.core.account.registry import get_registry
        reg = get_registry()
        cred = getattr(session, "_credential", {})
        ident = getattr(session, "_identity", {})
        nickname = ident.get("nickname", session.platform) or session.platform

        # 重试 3 次 (处理瞬时 SQLite 锁)
        last_err = None
        for attempt in range(3):
            try:
                aid = reg.create(session.platform, cred, identity=ident, nickname=nickname)
                session._account_id = aid
                # 成功: 清理任何 pending 文件
                self._delete_pending(session.platform, cred)
                try:
                    from app.core.metrics import inc_qr_confirmed
                    inc_qr_confirmed(session.platform)
                except Exception: pass
                return
            except Exception as e:
                last_err = e
                logger.warning("Registry 写入失败 (尝试 %d/3): %s", attempt + 1, e)
                # P0-1: _save_to_registry 是同步方法,time.sleep 阻塞
                # 影响有限(只有 700ms 总和),保留 sync 写法
                import time as _t
                _t.sleep(0.1 * (2 ** attempt))  # 100ms, 200ms, 400ms

        # 3 次都失败: 暂存到 pending 文件, 后台重试
        logger.error("Registry 写入最终失败, 暂存 credential 到 pending 文件: %s", last_err)
        self._save_pending(session.platform, cred, ident, nickname)
        session._account_id = "pending"
        try:
            from app.core.metrics import inc_qr_confirmed
            inc_qr_confirmed(session.platform)  # 仍视为"已扫码", 但入库失败
        except Exception: pass

    def _save_pending(self, platform: str, credential: dict, identity: dict, nickname: str):
        """暂存 credential 到文件, 后台重试入库"""
        try:
            from app.core.store import JsonStore
            from app.config import DATA_DIR
            pending = JsonStore("pending_credentials")
            key = f"{platform}_{int(time.time() * 1000)}"
            pending.set(key, {
                "platform": platform,
                "credential": credential,
                "identity": identity,
                "nickname": nickname,
                "saved_at": time.time(),
            })
        except Exception as e:
            logger.error("保存 pending credential 失败: %s", e)

    def _delete_pending(self, platform: str, credential: dict):
        """成功后清理 pending 记录"""
        try:
            from app.core.store import JsonStore
            pending = JsonStore("pending_credentials")
            all_items = pending.all()
            for k, v in all_items.items():
                if v.get("platform") == platform and v.get("credential") == credential:
                    pending.delete(k)
        except Exception: pass

    async def _retry_pending_credentials(self):
        """后台任务: 定期重试 pending credentials"""
        while True:
            try:
                await asyncio.sleep(60)  # 1 分钟检查一次
                from app.core.store import JsonStore
                from app.core.account.registry import get_registry
                pending = JsonStore("pending_credentials")
                all_items = pending.all()
                reg = get_registry()
                for key, item in all_items.items():
                    try:
                        aid = reg.create(
                            item["platform"],
                            item["credential"],
                            identity=item.get("identity", {}),
                            nickname=item.get("nickname", ""),
                        )
                        pending.delete(key)
                        logger.info("pending credential 重试入库成功: %s", aid)
                    except Exception as e:
                        logger.debug("pending credential 重试仍失败: %s", e)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("pending retry 异常")

    async def _destroy_session(self, session: QrLoginSession):
        if session.strategy.mode == "api":
            if session._http_client:
                try: await session._http_client.aclose()
                except Exception: pass
        else:
            try:
                if session._browser:
                    await session._browser.close()
            except Exception as e:
                logger.debug("关闭浏览器异常: %s", e)

    async def _purge_expired(self):
        """清理过期 session。在锁内 pop 引用，锁外销毁资源。
        跟踪销毁 task 引用，避免 GC 回收。"""
        expired = []
        async with self._lock:
            for sid in list(self._sessions):
                if self._sessions[sid].is_expired():
                    expired.append(self._sessions.pop(sid))
        # 锁外并发销毁，收集 task 防 GC
        for s in expired:
            task = asyncio.create_task(self._destroy_session(s))
            self._pending_destroys.add(task)
            task.add_done_callback(self._pending_destroys.discard)

    async def _cleanup_loop(self):
        while True:
            try:
                await asyncio.sleep(CLEANUP_INTERVAL)
                await self._purge_expired()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("QR 清理异常")


# ─── 全局单例 ─────────────────────────────────────────────

_qr_manager: QrLoginManager | None = None

def get_qr_manager() -> QrLoginManager:
    global _qr_manager
    if _qr_manager is None:
        _qr_manager = QrLoginManager()
    return _qr_manager
