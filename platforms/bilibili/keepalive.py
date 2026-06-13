from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.bilibili")


class BilibiliKeepAlive(KeepAliveStrategy):
    """B站保活策略 - 通过请求用户信息探测Cookie有效性"""

    def platform(self) -> str:
        return "bilibili"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            import requests as rq
            cookie = credential.get("cookie", "")
            if not cookie:
                return False
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36"
                ),
                "Cookie": cookie,
                "Referer": "https://www.bilibili.com/",
            }
            resp = rq.get("https://api.bilibili.com/x/web-interface/nav", headers=headers, timeout=10)
            data = resp.json()
            if data.get("code") != 0:
                logger.warning("账号 %s Cookie 可能失效 (code=%d)", account_id, data.get("code"))
                return False
            logger.debug("账号 %s 探活成功", account_id)
            return True
        except Exception:
            logger.debug("账号 %s 探活异常", account_id, exc_info=True)
            return False
