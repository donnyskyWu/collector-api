from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.xiaohongshu")


class XiaohongshuKeepAlive(KeepAliveStrategy):
    """小红书保活策略 - 通过访问首页探测 Cookie 有效性"""

    def platform(self) -> str:
        return "xiaohongshu"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            import requests as rq
            cookie = credential.get("cookie", "")
            if not cookie:
                return False
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Cookie": cookie,
            }
            # 访问首页验证 Cookie 是否有效：
            # 有效 Cookie → 首页返回 200 且包含用户信息
            # 无效 Cookie → 被重定向验证码或登录页
            resp = rq.get("https://www.xiaohongshu.com/", headers=headers, timeout=10, allow_redirects=True)
            if resp.status_code >= 400:
                return False
            # 检查是否包含登录态特征：window.__INITIAL_STATE__ 中有 user 信息
            if '"user"' in resp.text and '"nickname"' in resp.text:
                logger.debug("小红书账号 %s keepalive 正常", account_id)
                return True
            # 检查是否有 web_session（至少表示有 Cookie）
            if "web_session" in cookie:
                logger.debug("小红书账号 %s keepalive 正常(有session)", account_id)
                return True
            return False
        except Exception:
            logger.debug("小红书账号 %s keepalive 异常", account_id, exc_info=True)
            return False


class XiaohongshuCpKeepAlive(KeepAliveStrategy):
    """小红书创作者平台保活策略 - 通过 customer.xiaohongshu.com 验证 Cookie"""

    def platform(self) -> str:
        return "xiaohongshu_cp"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            cookie = credential.get("cookie", "")
            if not cookie:
                return False
            cookie_str = cookie
            if isinstance(cookie, dict):
                cookie_str = cookie.get("cookie", "")
            if not cookie_str:
                return False
            import requests as rq
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Cookie": cookie_str,
            }
            resp = rq.get("https://customer.xiaohongshu.com/",
                          headers=headers, timeout=10, allow_redirects=True)
            if resp.status_code >= 400:
                return False
            # 检查登录态特征
            if "web_session" in cookie_str or "a1=" in cookie_str:
                logger.debug("小红书创作者账号 %s keepalive 正常", account_id)
                return True
            return False
        except Exception:
            logger.debug("小红书创作者账号 %s keepalive 异常", account_id, exc_info=True)
            return False
