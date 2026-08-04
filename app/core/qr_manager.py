"""QR 登录会话管理器

支持两种模式：
1. browser — Playwright 截取 QR 元素 → 轮询登录成功
2. api     — 调用 API 获取 QR URL → 本地生成 QR → 轮询 API
"""

from __future__ import annotations
import asyncio
import base64
import io
import json
import logging
import re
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
    _api_state: dict = field(default_factory=dict)  # 多步 API 中间状态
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
                    try:
                        new_session = await self._create_api_session(strategy)
                    except Exception as api_err:
                        logger.warning("API QR 模式失败 %s: %s, 尝试浏览器降级", platform, api_err)
                        if strategy.login_url:
                            # 降级时使用 browser 策略副本，确保 poll 调用 _check_browser_login
                            import copy
                            browser_strat = copy.copy(strategy)
                            browser_strat.mode = "browser"
                            new_session = await self._create_browser_session(browser_strat)
                        else:
                            raise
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
            # 异常：记完整日志，超时返回 pending（可能只是没扫码），其他返回 expired
            logger.warning("QR poll error session=%s: %s: %s",
                          session_id[:8], type(exc).__name__, exc)
            err_name = type(exc).__name__
            if "Timeout" in err_name or "timeout" in err_name:
                return {"status": "pending", "message": "等待扫码中", "code": "POLL_RETRY"}
            return {"status": "expired", "message": f"检查登录状态异常: {err_name}: {exc}", "code": "POLL_ERROR"}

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
            from app.core.playwright_pool import release
            self._playwright = None
            self._pw_ready = False
            try: await release()
            except Exception: pass
        logger.info("QR 管理器已停止")

    # ═══════════════════════════════════════════════════════
    #  API 模式 — 无需浏览器
    # ═══════════════════════════════════════════════════════

    async def _create_api_session(self, strat: QrLoginStrategy) -> QrLoginSession:
        base_headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) AppleWebKit/537.36",
        }
        if strat.platform in ("kuaishou", "kuaishou_front"):
            base_headers["Referer"] = "https://www.kuaishou.com/"
        elif strat.platform == "bilibili":
            base_headers["Referer"] = "https://www.bilibili.com/"
            base_headers["Origin"] = "https://www.bilibili.com"
        client = httpx.AsyncClient(timeout=15, follow_redirects=True, headers=base_headers,
            transport=httpx.AsyncHTTPTransport(retries=1))

        try:
            qr_base64, api_key = "", ""
            qr_method = "api_generated"
            api_state: dict = {}

            if strat.platform in ("douyin", "douyin_front"):
                # 抖音 API: get_qrcode + check_qrconnect
                params = dict(strat.api_params or {})
                qr_resp = await client.get(strat.api_generate_url, params=params)
                qr_resp.raise_for_status()
                qr_data = qr_resp.json().get("data", {})
                if qr_data.get("error_code") != 0 and qr_data.get("error_code") is not None:
                    raise RuntimeError(f"抖音 QR 生成失败: {qr_data}")
                qr_b64 = qr_data.get("qrcode", "")
                if not qr_b64:
                    raise RuntimeError("抖音 QR 未返回 qrcode")
                qr_base64 = qr_b64
                qr_method = "douyin_api_png"
                api_key = qr_data.get("token", "")
                api_state["frontier_params"] = qr_data.get("frontier_params", {})
                logger.info("抖音 QR 生成成功 token=%s", api_key[:16] if api_key else "N/A")

            if strat.platform in ("kuaishou", "kuaishou_front"):
                # 快手 4 步 API: start → scanResult → acceptResult → callback
                params = strat.api_params or {}
                start_resp = await client.post(strat.api_generate_url, data=params)
                start_resp.raise_for_status()
                start_data = start_resp.json()
                if start_data.get("result") != 1:
                    raise RuntimeError(f"快手 QR start 失败: {start_data}")
                qr_b64 = start_data.get(strat.api_qrcode_field, "")
                if not qr_b64:
                    raise RuntimeError("快手 QR start 未返回 imageData")
                qr_base64 = qr_b64
                qr_method = "kuaishou_api_png"
                api_key = start_data.get(strat.api_key_field, "")
                api_state["qrLoginSignature"] = start_data.get("qrLoginSignature", "")
                api_state["expireTime"] = start_data.get("expireTime", 0)
                logger.info("快手 QR 生成成功 token=%s", api_key[:20] if api_key else "N/A")

            elif strat.platform == "xiaohongshu":
                # 小红书 API: qrcode/create → userinfo(轮询) → qrcode/status(确认)
                # 需要从现有账号获取真实 a1 Cookie 用于签名
                from app.core.account.registry import get_registry
                from platforms.xiaohongshu.signature import signature_generator
                xhs_accts = get_registry().list_by_platform("xiaohongshu")
                xhs_cookie = ""
                xhs_a1 = ""
                for acct in xhs_accts:
                    if acct.get("status") == "active":
                        cred = get_registry().get_credential(acct["account_id"]) or {}
                        xhs_cookie = cred.get("cookie", "") or cred.get("cookie_str", "")
                        if xhs_cookie:
                            for part in xhs_cookie.replace("; ", ";").split(";"):
                                if part.strip().startswith("a1="):
                                    xhs_a1 = part.strip()[3:]
                                    break
                        if xhs_a1:
                            break
                if not xhs_a1:
                    raise RuntimeError("小红书 API 模式需要已登录的账号 Cookie（含 a1）")

                body_str = '{"qr_type":1}'
                sig_h = await signature_generator.generate_headers(
                    "/api/sns/web/v1/login/qrcode/create", body_str, xhs_a1, "POST")
                if not sig_h:
                    raise RuntimeError("小红书签名生成失败")
                sig_h["Cookie"] = xhs_cookie if xhs_cookie else f"a1={xhs_a1}"
                create_resp = await client.post(
                    "https://edith.xiaohongshu.com/api/sns/web/v1/login/qrcode/create",
                    json={"qr_type": 1}, headers=sig_h)
                create_resp.raise_for_status()
                create_data = create_resp.json()
                if not create_data.get("success"):
                    raise RuntimeError(f"小红书 QR 创建失败: {create_data}")
                qr_url = create_data["data"]["url"]
                api_key = create_data["data"]["qr_id"]
                api_state["xhs_code"] = create_data["data"]["code"]
                api_state["xhs_a1"] = xhs_a1  # 保存 a1 给 poll 使用
                import qrcode as qrlib
                img = qrlib.make(qr_url)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                qr_base64 = base64.b64encode(buf.getvalue()).decode()
                qr_method = "xiaohongshu_api_qr"
                logger.info("小红书 QR 生成成功 id=%s", api_key[:16])

            elif strat.platform == "wechat_mp":
                # 微信公众号 5 步 API: GET / → startlogin → getqrcode → ask(轮询) → login
                ua = (strat.api_params or {}).get("ua",
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15")
                # Step 1: GET / (捕获 cookie)
                resp0 = await client.get("https://mp.weixin.qq.com/")
                # 手动跟随 302
                redirect_count = 0
                while resp0.status_code in (301, 302, 307, 308) and redirect_count < 5:
                    loc = resp0.headers.get("location", "")
                    resp0 = await client.get(loc if loc.startswith("http") else f"https://mp.weixin.qq.com{loc}")
                    redirect_count += 1
                # Step 2: 生成随机参数
                import random
                ts = str(int(time.time() * 1000))
                sessionid = ts + str(random.randint(100, 999))
                fingerprint = "0dffffa455b5a08f7a5d12448ec05c78"
                # Step 3: startlogin → 获取 uuid
                headers = {"User-Agent": ua, "Referer": "https://mp.weixin.qq.com/",
                          "Content-Type": "application/x-www-form-urlencoded"}
                body = (f"userlang=zh_CN&redirect_url=&login_type=3&sessionid={sessionid}"
                       f"&fingerprint={fingerprint}&token=&lang=zh_CN&f=json&ajax=1")
                resp1 = await client.post(
                    "https://mp.weixin.qq.com/cgi-bin/bizlogin?action=startlogin",
                    data=body, headers=headers)
                resp1.raise_for_status()
                wx_uuid = resp1.json().get("uuid", "")
                if not wx_uuid:
                    raise RuntimeError(f"微信 startlogin 失败: {resp1.text}")
                # Step 4: getqrcode → JPEG 二维码
                random_val = str(int(time.time() * 1000))
                resp2 = await client.get(
                    "https://mp.weixin.qq.com/cgi-bin/scanloginqrcode",
                    params={"action": "getqrcode", "random": random_val, "login_appid": wx_uuid},
                    headers={"User-Agent": ua, "Referer": "https://mp.weixin.qq.com/"})
                resp2.raise_for_status()
                ct = resp2.headers.get("content-type", "")
                if "image" not in ct or len(resp2.content) < 100:
                    raise RuntimeError(f"微信 getqrcode 返回非图片: ct={ct} len={len(resp2.content)}")
                qr_base64 = base64.b64encode(resp2.content).decode()
                qr_method = "wechat_mp_api_jpeg"
                api_key = wx_uuid
                api_state["fingerprint"] = fingerprint
                api_state["wx_cookie"] = "; ".join(f"{k}={v}" for k, v in dict(client.cookies).items())
                logger.info("微信公众号 QR 生成成功 uuid=%s", wx_uuid[:16])

            elif strat.platform == "xiaohongshu_cp":
                # 小红书创作者平台：POST qr-code → GET qr-code 轮询
                from platforms.xiaohongshu.signature import signature_generator
                body = strat.api_params or {}
                sig_headers = await signature_generator.generate_headers(
                    "/api/cas/customer/web/qr-code", '{"service":"https://creator.xiaohongshu.com"}', "", "POST")
                if not sig_headers:
                    raise RuntimeError("小红书 CP 签名生成失败")
                create_resp = await client.post(strat.api_generate_url, json=body, headers=sig_headers)
                create_resp.raise_for_status()
                create_data = create_resp.json()
                if not create_data.get("success"):
                    raise RuntimeError(f"小红书 CP QR 创建失败: {create_data}")
                qr_url = create_data["data"]["url"]
                api_key = create_data["data"]["id"]
                import qrcode as qrlib
                img = qrlib.make(qr_url)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                qr_base64 = base64.b64encode(buf.getvalue()).decode()
                qr_method = "xiaohongshu_cp_api_qr"
                logger.info("小红书创作者 QR 生成成功 id=%s", api_key[:16])

            elif strat.platform == "bilibili":
                # 标准 API 模式（B站）：GET 获取 qr_url → 本地生成 QR
                resp = await client.get(strat.api_generate_url, params=strat.api_generate_params)
                resp.raise_for_status()
                data = resp.json()
                if data.get("code") != 0:
                    raise RuntimeError(f"B站 API 返回错误: {data.get('message', data)}")
                body = data.get("data", data)
                qr_url = body[strat.api_qrcode_field]
                api_key = body[strat.api_key_field]
                import qrcode as qrlib
                img = qrlib.make(qr_url)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                qr_base64 = base64.b64encode(buf.getvalue()).decode()

            elif strat.platform == "wechat_channels":
                # 视频号 OAuth API 模式
                # Step 1: GET OAuth 页面 → 提取 uuid
                oauth_params = strat.api_params or {}
                oauth_querystr = "&".join(f"{k}={v}" for k, v in oauth_params.items())
                oauth_url = f"{strat.api_generate_url}?{oauth_querystr}"
                resp0 = await client.get(oauth_url)
                html = resp0.text

                # 从 HTML 中提取 uuid（出现在 /connect/qrcode/{uuid} 引用中）
                connect_qrs = re.findall(r'/connect/qrcode/([a-zA-Z0-9_\-]+)', html)
                if not connect_qrs:
                    raise RuntimeError("视频号 OAuth 页面未找到 uuid")
                wx_uuid = connect_qrs[0]

                # Step 2: GET /connect/qrcode/{uuid} → JPEG 二维码
                qr_img_url = f"https://open.weixin.qq.com/connect/qrcode/{wx_uuid}"
                img_resp = await client.get(qr_img_url)
                ct = img_resp.headers.get("content-type", "")
                if "image" not in ct or len(img_resp.content) < 500:
                    raise RuntimeError(f"视频号 QR 图片获取失败: ct={ct} len={len(img_resp.content)}")

                qr_base64 = base64.b64encode(img_resp.content).decode()
                qr_method = "wechat_channels_api_jpeg"
                api_key = wx_uuid
                api_state = {"last": ""}
                logger.info("视频号 QR 生成成功 uuid=%s", wx_uuid[:20])

            else:
                raise RuntimeError(f"API 模式未实现: {strat.platform}")

            session = QrLoginSession(
                session_id=uuid.uuid4().hex, platform=strat.platform, strategy=strat,
                qrcode_base64=qr_base64, qr_method=qr_method,
                _api_key=api_key, _http_client=client,
            )
            session._api_state = api_state
            return session

        except Exception:
            await client.aclose()
            raise

    async def _check_api_login(self, session: QrLoginSession) -> tuple[str, dict]:
        """返回值: ("pending" | "confirmed" | "expired", data)"""
        strat = session.strategy
        client = session._http_client
        codes = strat.api_poll_codes

        if strat.platform in ("douyin", "douyin_front"):
            # 抖音 API: 轮询 check_qrconnect
            token = session._api_key
            body = {"need_logo": "false", "token": token, "is_new_login": "1",
                    "next": "https://www.douyin.com", "need_short_url": "true"}
            if strat.api_params.get("is_frontier") == "true":
                body["is_frontier"] = "true"
            resp = await client.post(strat.api_poll_url, data=body)
            resp.raise_for_status()
            data = resp.json().get("data", {})
            status = data.get("status", "")

            if status == codes.get("confirmed"):
                # 扫码成功 → 获取 Cookie
                cookies = {}
                for c in client.cookies.jar:
                    if hasattr(c, "domain"):
                        cookies[c.name] = c.value
                cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
                user_data = data.get("user_data", {})
                return "confirmed", {
                    "credential": {"cookie": cookie_str},
                    "identity": {"nickname": user_data.get("screen_name", ""),
                                "user_id": str(user_data.get("user_id", ""))},
                }
            if data.get("account_flow") == "verify":
                # MFA 二次验证触发
                return "expired", {"error": "MFA 二次验证，当前不支持自动处理"}
            if status == codes.get("expired"):
                return "expired", {"status": status}
            return "pending", {}

        if strat.platform == "xiaohongshu":
            # 小红书 poll: qrcode/userinfo → qrcode/status
            # 需要同 qrcode/create 一样的 X-S/X-T 签名和 a1 Cookie
            token = session._api_key
            code = session._api_state.get("xhs_code", "")
            xhs_a1 = session._api_state.get("xhs_a1", "")
            body = json.dumps({"qrId": token, "code": code})

            from platforms.xiaohongshu.signature import signature_generator
            sig_h = await signature_generator.generate_headers(
                "/api/qrcode/userinfo", body, xhs_a1, "POST")
            if sig_h:
                client.headers.update({k: v for k, v in sig_h.items() if k != "Cookie"})
                if xhs_a1 and "Cookie" not in client.headers:
                    client.headers["Cookie"] = f"a1={xhs_a1}"

            resp = await client.post("https://edith.xiaohongshu.com/api/qrcode/userinfo",
                                      content=body, headers={"Content-Type": "application/json;charset=UTF-8"})
            resp.raise_for_status()
            data = resp.json()
            code_status = data.get("data", {}).get("codeStatus", 0)
            codes = strat.api_poll_codes

            if str(code_status) == str(codes.get("confirmed")):
                # 确认 → qrcode/status（同样需要签名）
                status_sig = await signature_generator.generate_headers(
                    f"/api/sns/web/v1/login/qrcode/status?qr_id={token}&code={code}",
                    "", xhs_a1, "GET")
                status_headers = {}
                if status_sig:
                    status_headers.update({k: v for k, v in status_sig.items() if k != "Cookie"})
                if xhs_a1:
                    status_headers["Cookie"] = f"a1={xhs_a1}"
                status_resp = await client.get(
                    "https://edith.xiaohongshu.com/api/sns/web/v1/login/qrcode/status",
                    params={"qr_id": token, "code": code}, headers=status_headers)
                status_resp.raise_for_status()
                login_info = status_resp.json().get("data", {}).get("login_info", {})
                cookies = {}
                for c in client.cookies.jar:
                    if hasattr(c, "domain"):
                        cookies[c.name] = c.value
                cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
                return "confirmed", {
                    "credential": {"cookie": cookie_str,
                                  "session": login_info.get("session", ""),
                                  "secure_session": login_info.get("secure_session", "")},
                    "identity": {"user_id": login_info.get("user_id", "")},
                }
            if str(code_status) == str(codes.get("scanned")):
                return "pending", {"scanned": True}
            if str(code_status) == str(codes.get("expired")):
                return "expired", {}
            return "pending", {}

        if strat.platform == "wechat_mp":
            # 微信公众号: action=ask 轮询 → action=login 最终登录
            fingerprint = session._api_state.get("fingerprint", "0dffffa455b5a08f7a5d12448ec05c78")
            ua = (strat.api_params or {}).get("ua", "Mozilla/5.0 Safari/605.1.15")
            resp = await client.get(strat.api_poll_url,
                params={"action": "ask", "fingerprint": fingerprint, "token": "",
                        "lang": "zh_CN", "f": "json", "ajax": "1"},
                headers={"User-Agent": ua, "Referer": "https://mp.weixin.qq.com/"})
            resp.raise_for_status()
            data = resp.json()
            status = data.get("status")
            codes = strat.api_poll_codes

            if status == codes.get("confirmed"):
                # 扫码成功 → action=login 获取最终凭据
                login_resp = await client.post(
                    "https://mp.weixin.qq.com/cgi-bin/bizlogin?action=login",
                    data={"userlang": "zh_CN", "redirect_url": "", "cookie_forbidden": "0",
                          "cookie_cleaned": "0", "plugin_used": "0", "login_type": "3",
                          "fingerprint": fingerprint, "token": "", "lang": "zh_CN",
                          "f": "json", "ajax": "1"},
                    headers={"User-Agent": ua, "Content-Type": "application/x-www-form-urlencoded",
                            "Referer": "https://mp.weixin.qq.com/"})
                login_resp.raise_for_status()
                login_data = login_resp.json()
                redirect_url = login_data.get("redirect_url", "")
                token_m = re.search(r'token=(\d+)', redirect_url)
                token = token_m.group(1) if token_m else ""
                cookies = {}
                for c in client.cookies.jar:
                    if hasattr(c, "domain"):
                        cookies[c.name] = c.value
                cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
                return "confirmed", {
                    "credential": {"cookie": cookie_str, "token": token},
                    "identity": {"nickname": "公众号用户"},
                }
            if str(status) == str(codes.get("pending")):
                return "pending", {}
            if str(status) == str(codes.get("scanned")):
                return "pending", {"scanned": True}
            return "pending", {}

        if strat.platform == "xiaohongshu_cp":
            # 小红书创作者平台：GET qr-code 轮询
            from platforms.xiaohongshu.signature import signature_generator
            api_key = session._api_key
            params = dict(strat.api_params or {})
            params["qr_code_id"] = api_key
            import urllib.parse
            qs = urllib.parse.urlencode(params)
            sig_headers = await signature_generator.generate_headers(
                f"/api/cas/customer/web/qr-code?{qs}", "", "", "GET")
            if sig_headers:
                resp = await client.get(strat.api_poll_url, params=params, headers=sig_headers)
            else:
                resp = await client.get(strat.api_poll_url, params=params)
            resp.raise_for_status()
            data = resp.json()
            if not data.get("success"):
                return "expired", {}
            status = data.get("data", {}).get("status")
            codes = strat.api_poll_codes

            if status == codes.get("confirmed"):
                user_data = data.get("data", {})
                cookies = {}
                for c in client.cookies.jar:
                    if hasattr(c, "domain"):
                        cookies[c.name] = c.value
                cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
                return "confirmed", {
                    "credential": {"cookie": cookie_str},
                    "identity": {"nickname": "小红书创作者",
                                "user_id": user_data.get("user_id", "")},
                }
            if status == codes.get("scanned"):
                return "pending", {"scanned": True}
            if status in (codes.get("expired"), 0):
                return "expired", {"status": status}
            return "pending", {}

        if strat.platform in ("kuaishou", "kuaishou_front"):
            # 快手 4 步流程（当前处于步骤2: 轮询扫描状态）
            token = session._api_key
            sig = session._api_state.get("qrLoginSignature", "")
            params = strat.api_params or {}

            # Step 2: 轮询 scanResult（快手是长轮询，设短超时）
            body = {"qrLoginToken": token, "qrLoginSignature": sig,
                    "channelType": params.get("channelType", "UNKNOWN"),
                    "isWebSig4": params.get("isWebSig4", "true")}
            poll_data = None
            try:
                poll_client = httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=5.0),
                    transport=httpx.AsyncHTTPTransport(retries=0))
                resp = await poll_client.post(strat.api_poll_url, data=body)
                await poll_client.aclose()
                poll_data = resp.json()
            except Exception:
                # 超时 = 用户未扫码，返回 pending
                return "pending", {}
            result = poll_data.get("result")

            if result == codes.get("confirmed") and poll_data.get("user"):
                # 扫码成功 → Step 3: acceptResult
                accept_body = {"qrLoginToken": token, "qrLoginSignature": sig,
                              "sid": params.get("sid", ""),
                              "channelType": params.get("channelType", "UNKNOWN"),
                              "isWebSig4": params.get("isWebSig4", "true")}
                accept_resp = await client.post(strat.api_accept_url, data=accept_body)
                accept_resp.raise_for_status()
                accept_data = accept_resp.json()
                qr_token = accept_data.get("qrToken", "")

                # Step 4: callback（获取最终凭据）
                callback_resp = await client.post(strat.api_callback_url, data={"qrToken": qr_token})
                callback_resp.raise_for_status()
                cb_data = callback_resp.json()

                # 提取 Cookie 和凭据
                cookies = {}
                for c in client.cookies.jar:
                    if hasattr(c, "domain") and any(d in str(c.domain) for d in strat.cookie_domains):
                        cookies[c.name] = c.value
                cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
                # 从 callback 响应提取关键字段
                nick = cb_data.get("userName", "") or cb_data.get("userId", "")
                nick = str(nick)
                credential = {"cookie": cookie_str}
                for k in ("kuaishou.server.webday7_st", "kuaishou.web.cp.api_st", "passToken", "kuaishou.server.webday7.at"):
                    if k in cb_data:
                        credential[k] = cb_data[k]
                return "confirmed", {
                    "credential": credential,
                    "identity": {"nickname": nick or f"{strat.platform}用户"},
                }

            if result == codes.get("expired"):
                return "expired", {"result": result}

            return "pending", {}

        # 视频号 OAuth 长轮询
        if strat.platform == "wechat_channels":
            wx_uuid = session._api_key
            last = session._api_state.get("last", "")
            longpoll_url = f"{strat.api_poll_url}?uuid={wx_uuid}"
            if last:
                longpoll_url += f"&last={last}"

            try:
                poll_resp = await client.get(longpoll_url, timeout=httpx.Timeout(35.0))
            except httpx.TimeoutException:
                # 长轮询 30s 超时 = 未扫码
                return "pending", {}
            except Exception:
                return "pending", {}

            resp_text = poll_resp.text
            errcode_m = re.search(r'wx_errcode\s*=\s*(\d+)', resp_text)

            if not errcode_m:
                return "pending", {}

            errcode = int(errcode_m.group(1))

            if errcode == 405:
                # 扫码确认成功，获取授权码
                code_m = re.search(r"""wx_code\s*=\s*['"]([^'"]+)['"]""", resp_text)
                if not code_m:
                    return "expired", {"error": "视频号长轮询返回 405 但未含 wx_code"}
                wx_code = code_m.group(1)
                redirect_uri = strat.api_params.get("redirect_uri", "")
                callback_url = f"{redirect_uri}?code={wx_code}&state="

                # callback 页面使用 postMessage 与 parent window 通信来设置 cookie
                # httpx 无法执行 JS，须用 Playwright 提取
                wx_cookies: dict[str, str] = {}
                from app.core.playwright_pool import acquire as _pw_acquire
                try:
                    pw = await _pw_acquire()
                    browser = await pw.chromium.launch(headless=True, args=[
                        "--no-sandbox", "--no-proxy-server",
                        "--disable-blink-features=AutomationControlled",
                    ])
                    pw_ctx = await browser.new_context(
                        viewport={"width": 1280, "height": 800},
                        locale="zh-CN",
                        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    )
                    pw_page = await pw_ctx.new_page()
                    await pw_page.goto(callback_url, wait_until="domcontentloaded", timeout=20000)
                    await asyncio.sleep(5)
                    pw_cookies = await pw_ctx.cookies()
                    for c in pw_cookies:
                        n, v = c.get("name", ""), c.get("value", "")
                        if n and v:
                            wx_cookies[n] = v
                    await browser.close()
                except Exception as e:
                    logger.warning("视频号 Playwright 回调 cookie 提取失败: %s", e)

                wx_cookie_str = "; ".join(f"{k}={v}" for k, v in wx_cookies.items())
                # 无 sessionid 则不可用：禁止空 cookie 伪 confirmed（OA 会报 Cookie 凭证不完整）
                if not wx_cookie_str or "sessionid" not in wx_cookie_str:
                    logger.warning(
                        "视频号扫码确认但未提取到 sessionid cookie (got=%s keys)",
                        list(wx_cookies.keys()),
                    )
                    return "expired", {
                        "error": "视频号扫码成功但未获取到 sessionid，请重试或手动粘贴 Cookie",
                    }
                return "confirmed", {
                    "credential": {"cookie": wx_cookie_str},
                    "identity": {"nickname": "视频号用户"},
                }

            if errcode == 402:
                # 已扫码，等待确认 — 更新 last 值
                last_m = re.search(r"""wx_last\s*=\s*['"]([^'"]+)['"]""", resp_text)
                if last_m:
                    session._api_state["last"] = last_m.group(1)
                return "pending", {"scanned": True}

            if errcode == 403:
                return "expired", {"errcode": 403}

            return "pending", {}

        # B站标准 API 模式
        resp = await client.get(strat.api_poll_url, params={"qrcode_key": session._api_key})
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            return "pending", {}

        poll_code = data.get("data", {}).get("code", -1)
        if poll_code == codes.get("confirmed"):
            cookies = {}
            for cookie in client.cookies.jar:
                if hasattr(cookie, "domain") and any(d in str(cookie.domain) for d in strat.cookie_domains):
                    cookies[cookie.name] = cookie.value
            cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
            return "confirmed", {
                "credential": {"cookie": cookie_str},
                "identity": {},
                "nickname": f"{strat.platform}用户",
            }
        if poll_code == codes.get("expired"):
            return "expired", {"poll_code": poll_code}
        return "pending", {}

    # ═══════════════════════════════════════════════════════
    #  Browser 模式 — Playwright 截取 QR
    # ═══════════════════════════════════════════════════════

    async def _create_browser_session(self, strat: QrLoginStrategy) -> QrLoginSession:
        await self._ensure_pw()

        # QR 接口是服务端无头能力，禁止任何策略降级为可见浏览器。
        # 即使旧配置仍写入 use_headless=False，也必须强制无头运行。
        headless = True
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
        # 所有平台都需要 --no-proxy-server 防止系统代理干扰
        # 快手额外敏感自动化参数，只保留必要参数
        if strat.platform in ("kuaishou", "kuaishou_front"):
            launch_kwargs["args"] = [
                "--no-sandbox",
                "--no-proxy-server",
                "--proxy-server='direct://'",
                "--proxy-bypass-list=*",
            ]
        else:
            launch_kwargs["args"] = [
                "--no-sandbox",
                "--no-proxy-server",
                "--proxy-server='direct://'",
                "--proxy-bypass-list=*",
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
                "--disable-web-security",
                "--disable-dev-shm-usage",
                "--disable-infobars",
            ]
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
            context_kwargs = dict(
                viewport={"width": 1280, "height": 800}, locale="zh-CN",
                timezone_id="Asia/Shanghai")
            # 不覆盖快手的原生 Chrome UA，避免版本指纹不一致触发 201796964。
            if strat.platform != "kuaishou":
                context_kwargs["user_agent"] = (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            context = await browser.new_context(**context_kwargs)
            page = await context.new_page()
            # 快手/微信公众号的登录页会将 stealth/ webdriver 补丁判定为非法请求
            # (201796964 / QR 元素不可见)，因此保留原生无头 Chrome；其他平台使用 stealth。
            if strat.platform not in ("kuaishou", "kuaishou_front", "wechat_mp"):
                try:
                    from playwright_stealth import Stealth
                    await Stealth().apply_stealth_async(context)
                except Exception:
                    try:
                        from playwright_stealth import stealth_async
                        await stealth_async(page)
                    except Exception:
                        pass
            qr_base64 = ""
            qr_method = ""
            douyin_token = ""
            # 抖音专用：page.goto 前注册响应监听器捕获 token+qr_url
            if strat.platform in ("douyin", "douyin_front"):
                from urllib.parse import urlparse, parse_qs
                dy_tok_future: asyncio.Future = asyncio.get_event_loop().create_future()
                dy_tok_handler = None

                async def _dy_capture(resp):
                    if '/passport/web/get_qrcode/' in resp.url:
                        try:
                            j = await resp.json()
                            d = j.get("data", {})
                            if d.get("error_code") == 0 and d.get("token"):
                                dy_tok_future.set_result(d)
                        except Exception as e:
                            if not dy_tok_future.done():
                                dy_tok_future.set_exception(e)

                page.on("response", _dy_capture)
                dy_tok_handler = _dy_capture

            await page.goto(strat.login_url, wait_until="domcontentloaded", timeout=30000)

            # 提取 token + qrcode_index_url 生成本地 QR，注入页面内轮询
            if strat.platform in ("douyin", "douyin_front"):
                tok = ""
                try:
                    api_d = await asyncio.wait_for(dy_tok_future, timeout=8.0)
                    tok = api_d.get("token", "")
                    index_url = api_d.get("qrcode_index_url", "")
                    if index_url:
                        import qrcode as qrlib
                        img = qrlib.make(index_url)
                        buf = io.BytesIO()
                        img.save(buf, format="PNG")
                        qr_base64 = base64.b64encode(buf.getvalue()).decode()
                        qr_method = "douyin_qr_url_generated"
                        douyin_token = tok
                except (asyncio.TimeoutError, Exception) as e:
                    logger.debug("抖音 QR token 获取失败: %s", e)
                finally:
                    if dy_tok_handler:
                        try: page.remove_listener("response", dy_tok_handler)
                        except: pass

                # 注入自建轮询
                if tok:
                    try:
                        await page.evaluate(f"""
                            window.__dy_qr_token = '{tok}';
                            window.__dy_qr_status = 'ready';
                            window.__dy_qr_poll_started = true;
                            setInterval(function() {{
                                var f = new URLSearchParams();
                                f.append('token', window.__dy_qr_token);
                                f.append('need_logo', 'false');
                                f.append('is_new_login', '1');
                                f.append('is_frontier', 'true');
                                f.append('next', 'https://creator.douyin.com');
                                fetch('/passport/web/check_qrconnect/?aid=2906', {{
                                    method: 'POST', body: f, credentials: 'include'
                                }}).then(function(r){{return r.json();}})
                                .then(function(j2){{
                                    window.__dy_qr_status = (j2.data && j2.data.status) || 'error';
                                }}).catch(function(){{}});
                            }}, 3000);
                        """)
                        logger.debug("抖音轮询注入成功")
                    except Exception as e:
                        logger.debug("抖音轮询注入失败: %s", e)

            # 等待 QR 元素出现（最多等 15s，轮询 dom）
            for _ in range(15):
                found = await page.evaluate(
                    """(sels) => sels.some(s => document.querySelector(s) !== null)""",
                    strat.qr_selectors[:3],
                )
                if found:
                    break
                await asyncio.sleep(1)

            if strat.pre_click_selector:
                try:
                    btn = page.locator(strat.pre_click_selector).first
                    if await btn.count() > 0:
                        await btn.click()
                        await asyncio.sleep(2)
                except Exception:
                    pass

            # 截图全页兜底（抖音 QR 从 canvas 截取）
            if not qr_base64:
                try:
                    qr_base64, qr_method = await self._capture_qr(page, strat)
                except Exception:
                    pass
            if not qr_base64:
                # 截图整个视口作为最后兜底
                buf = await page.screenshot(type="png", full_page=False)
                qr_base64 = base64.b64encode(buf).decode()
                qr_method = "full_page_fallback"

            session = QrLoginSession(
                session_id=uuid.uuid4().hex, platform=strat.platform,
                strategy=strat, qrcode_base64=qr_base64, qr_method=qr_method,
                _browser=browser, _context=context, _page=page,
            )
            session._api_key = douyin_token
            return session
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
        import asyncio as _asyncio
        for selector in strat.qr_selectors:
            try:
                el = page.locator(selector).first
                if await el.count() > 0:
                    try:
                        buf = await _asyncio.wait_for(el.screenshot(type="png"), timeout=2.0)
                        if buf and len(buf) > 500:
                            return base64.b64encode(buf).decode(), f"platform:{selector}"
                    except Exception:
                        continue
            except Exception:
                continue
        buf = await page.screenshot(type="png", full_page=False)
        return base64.b64encode(buf).decode(), "full_page_fallback"



    async def _check_browser_login(self, session: QrLoginSession) -> tuple[str, dict]:
        """返回值: ("pending" | "confirmed" | "expired", data)

        对抖音读取页面内自建轮询的 __dy_qr_status 变量。
        其他平台依次检查 url_contains → cookie_exists → cookie_name_contains。
        """
        page = session._page
        strat = session.strategy

        # ── 抖音专用：读取自建轮询结果 ──
        if strat.platform in ("douyin", "douyin_front"):
            try:
                qr_status = await asyncio.wait_for(
                    page.evaluate("() => window.__dy_qr_status || 'init'"), timeout=5.0)
                if qr_status == "confirmed":
                    cred = await self._extract_credential(session)
                    ident = await self._extract_identity(session)
                    return "confirmed", {"credential": cred, "identity": ident}
                if qr_status in ("expired", "error"):
                    return "expired", {"status": qr_status}
            except Exception:
                pass

        # ── URL 检查 ──
        if strat.success_detector == "url_contains":
            try:
                if strat.success_value in page.url:
                    cred = await self._extract_credential(session)
                    ident = await self._extract_identity(session)
                    return "confirmed", {"credential": cred, "identity": ident}
            except Exception:
                pass

        # ── Cookie 检查 ──
        try:
            cookies = await session._context.cookies()
            cookie_names = [c["name"] for c in cookies]
            for target in strat.cookie_name_contains:
                if any(target in n for n in cookie_names):
                    cred = await self._extract_credential(session)
                    ident = await self._extract_identity(session)
                    return "confirmed", {"credential": cred, "identity": ident}
        except Exception:
            pass

        # ── cookie_exists 精确匹配 ──
        if strat.success_detector == "cookie_exists":
            try:
                cookies = await session._context.cookies()
                names = [c["name"] for c in cookies]
                if strat.success_value in names:
                    cred = await self._extract_credential(session)
                    ident = await self._extract_identity(session)
                    return "confirmed", {"credential": cred, "identity": ident}
            except Exception:
                pass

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
            from app.core.playwright_pool import acquire
            self._playwright = await acquire()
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
