"""登录业务逻辑。"""
from __future__ import annotations

import base64
import re
import time
import uuid

from .browser import browser_manager
from .cookie_manager import cookie_manager

# 二维码会话状态
_qr_session: dict = {}


async def login_by_qrcode() -> dict:
    """打开登录页，截取二维码返回。

    Returns:
        {"session_id": str, "qrcode_base64": str, "expires_at": float}
    """
    global _qr_session
    session_id = uuid.uuid4().hex[:16]

    # 启动有头浏览器到小红书登录页
    page = await browser_manager.navigate_login()
    await page.wait_for_timeout(3000)

    # 截取二维码区域（登录页中间/右侧的 QR code 元素）
    qr_el = await page.query_selector(
        '.qrcode-img, [class*="qrcode"], [class*="qr-code"], canvas, .login-qrcode img'
    )
    if qr_el:
        screenshot = await qr_el.screenshot(type="png")
    else:
        # 降级：截取整个页面
        screenshot = await page.screenshot(type="png", full_page=False)

    qrcode_base64 = base64.b64encode(screenshot).decode("utf-8")
    expires_at = time.time() + 300  # 5 分钟过期

    _qr_session = {
        "session_id": session_id,
        "expires_at": expires_at,
        "finalized": False,
    }

    return {
        "session_id": session_id,
        "qrcode_base64": qrcode_base64,
        "expires_at": expires_at,
    }


async def check_login_status() -> dict:
    """轮询检查扫码登录状态。

    前端通过此接口轮询，检测到登录成功后自动保存 Cookie、提取 user_id、关闭浏览器。
    """
    global _qr_session
    page = browser_manager.page

    # 二维码过期检查
    if _qr_session.get("expires_at") and time.time() > _qr_session["expires_at"]:
        await browser_manager.close()
        _qr_session = {}
        return {"logged_in": False, "expired": True, "user_id": None, "nickname": None}

    if not page:
        return {"logged_in": False, "expired": False, "user_id": None, "nickname": None}

    try:
        current_url = page.url.lower()
        # 登录成功 = URL 已离开登录页
        if "login" not in current_url or "explore" in current_url:
            cookies = await browser_manager.context.cookies()
            has_session = any(c.get("name") == "web_session" for c in cookies)
            if has_session:
                # 保存 Cookie
                cookie_str = "; ".join(
                    f"{c['name']}={c['value']}" for c in cookies if c.get("value")
                )
                cookie_manager.save(cookies, cookie_str)

                # 导航到个人主页获取 user_id
                user_id = None
                nickname = None
                try:
                    await page.goto(
                        "https://www.xiaohongshu.com/user/profile/self",
                        wait_until="domcontentloaded",
                        timeout=15000,
                    )
                    await page.wait_for_timeout(2000)
                    m = re.search(r'/user/profile/([a-f0-9]+)', page.url)
                    if m:
                        user_id = m.group(1)
                    # 提取昵称
                    name_el = await page.query_selector(
                        '.nickname, .username, .user-name, [class*="nickname"]'
                    )
                    if name_el:
                        nickname = await name_el.inner_text()
                except Exception:
                    pass

                # 登录完成，关闭浏览器
                await browser_manager.close()
                _qr_session = {}

                return {
                    "logged_in": True,
                    "expired": False,
                    "user_id": user_id,
                    "nickname": nickname or "",
                }
    except Exception:
        pass

    return {"logged_in": False, "expired": False, "user_id": None, "nickname": None}


async def login_by_cookie(cookie_str: str) -> dict:
    """直接设置 Cookie 登录，并尝试探活获取 user_id。

    Returns:
        {"logged_in": bool, "nickname": str | None, "user_id": str | None}
    """
    from .session import parse_cookie_str, validate_cookie, missing_cookie_message, probe_self

    missing = validate_cookie(cookie_str)
    if missing:
        return {
            "logged_in": False,
            "nickname": None,
            "user_id": None,
            "error": missing_cookie_message(missing),
        }

    cookies, _ = parse_cookie_str(cookie_str)
    cookie_manager.save(cookies, cookie_str)

    from app.core.account.registry import get_registry
    reg = get_registry()
    for acct in reg.list_by_platform("xiaohongshu"):
        cred = reg.get_credential(acct["account_id"]) or {}
        if cred.get("cookie") == cookie_str:
            self_info = await probe_self(acct["account_id"], cookie_str)
            if self_info:
                return {
                    "logged_in": True,
                    "nickname": self_info.get("nickname"),
                    "user_id": self_info.get("user_id"),
                }

    return {"logged_in": True, "nickname": None, "user_id": None}


def _parse_cookie_str(cookie_str: str) -> list[dict]:
    """解析 Cookie 字符串为 Playwright 格式。"""
    cookies = []
    for item in cookie_str.split(";"):
        item = item.strip()
        if "=" not in item:
            continue
        name, value = item.split("=", 1)
        cookies.append({
            "name": name.strip(),
            "value": value.strip(),
            "domain": ".xiaohongshu.com",
            "path": "/",
        })
    return cookies


async def logout():
    """登出：清空 Cookie，关闭浏览器。"""
    cookie_manager.clear()
    await browser_manager.close()
