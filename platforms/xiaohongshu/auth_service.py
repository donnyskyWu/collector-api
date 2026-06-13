"""登录业务逻辑。"""
from __future__ import annotations

import base64
import uuid

from .browser import browser_manager
from .cookie_manager import cookie_manager


async def login_by_qrcode() -> dict:
    """生成二维码，等待用户扫码登录。

    Returns:
        {"session_id": str, "qrcode_base64": str}
    """
    session_id = uuid.uuid4().hex[:16]

    # 启动浏览器到小红书登录页
    page = await browser_manager.navigate_login()
    await page.wait_for_timeout(2000)

    # 截图二维码区域作为 base64 返回
    # 小红书登录页的二维码通常在右侧或中间
    screenshot = await page.screenshot(type="png", full_page=False)
    qrcode_base64 = base64.b64encode(screenshot).decode("utf-8")

    return {
        "session_id": session_id,
        "qrcode_base64": qrcode_base64,
    }


async def check_login_status() -> dict:
    """检查当前登录状态，不会阻塞等待。

    Returns:
        {"logged_in": bool, "nickname": str | None, "avatar": str | None}
    """
    return {
        "logged_in": cookie_manager.is_valid(),
        "nickname": None,
        "avatar": None,
    }


async def login_by_cookie(cookie_str: str) -> dict:
    """直接设置 Cookie 登录。

    Returns:
        {"logged_in": bool, "nickname": str | None}
    """
    # 解析并保存 Cookie
    cookies = _parse_cookie_str(cookie_str)
    cookie_manager.save(cookies, cookie_str)

    # Cookie 已保存，标记为已登录
    return {"logged_in": True, "nickname": None, "avatar": None}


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


async def _fetch_user_info() -> dict:
    """从已登录会话获取用户信息。"""
    page = browser_manager.page
    if not page:
        return {"logged_in": True, "nickname": None, "avatar": None}

    try:
        info = await page.evaluate("""
        () => {
            try {
                const el = document.querySelector('.user-profile, .avatar-container, [class*="avatar"]');
                const name = document.querySelector('.nickname, .username, .user-name');
                const img = el?.querySelector('img');
                return {
                    nickname: name?.textContent?.trim() || el?.getAttribute('title') || '',
                    avatar: img?.src || '',
                };
            } catch(e) { return {}; }
        }
        """)
        return {
            "logged_in": True,
            "nickname": info.get("nickname") or cookie_manager.cookie_str[:20],
            "avatar": info.get("avatar"),
        }
    except Exception:
        return {"logged_in": True, "nickname": None, "avatar": None}


async def logout():
    """登出：清空 Cookie。"""
    cookie_manager.clear()
    await browser_manager.close()
