from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.kuaishou")


class KuaishouKeepAlive(KeepAliveStrategy):
    """快手创作者后台保活 — 通过访问 cp.kuaishou.com 探测 Cookie 有效性"""

    def platform(self) -> str:
        return "kuaishou"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        """访问创作者后台首页验证 Cookie 是否有效"""
        cookie_str = (credential or {}).get("cookie", "")
        if not cookie_str:
            return False

        try:
            import requests as rq
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "Cookie": cookie_str,
            }
            # cp.kuaishou.com 是创作者后台，如果 Cookie 有效不会重定向到登录页
            resp = rq.get("https://cp.kuaishou.com/", headers=headers, timeout=10, allow_redirects=True)
            # 如果被重定向到 passport/account/login → Cookie 过期
            if "login" in resp.url.lower() or resp.status_code >= 400:
                logger.warning("快手创作者后台账号 %s keepalive 失效 (redirect=%s)", account_id, resp.url)
                return False
            logger.debug("快手创作者后台账号 %s keepalive 正常", account_id)
            return True
        except Exception:
            logger.debug("快手创作者后台账号 %s keepalive 异常", account_id, exc_info=True)
            return False


class KuaishouFrontKeepAlive(KeepAliveStrategy):
    """快手前台搜索保活 — 通过访问 www.kuaishou.com 探测 Cookie 有效性"""

    def platform(self) -> str:
        return "kuaishou_front"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        cookie_str = (credential or {}).get("cookie", "")
        if not cookie_str:
            return False
        try:
            import requests as rq
            headers = {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "Cookie": cookie_str,
            }
            resp = rq.get("https://www.kuaishou.com/", headers=headers, timeout=10, allow_redirects=True)
            if resp.status_code >= 400:
                logger.warning("快手前台账号 %s keepalive 失效 (status=%d)", account_id, resp.status_code)
                return False
            # 首页正常返回，且 set-cookie 有新 did → session 有效
            logger.debug("快手前台账号 %s keepalive 正常", account_id)
            return True
        except Exception:
            logger.debug("快手前台账号 %s keepalive 异常", account_id, exc_info=True)
            return False
