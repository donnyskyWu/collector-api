from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.xiaohongshu")


class XiaohongshuKeepAlive(KeepAliveStrategy):
    """小红书保活策略 - 通过请求 explore 页面探测 Cookie 有效性"""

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
                    "Chrome/126.0.0.0 Safari/537.36"
                ),
                "Cookie": cookie,
                "Referer": "https://www.xiaohongshu.com/",
            }
            resp = rq.get("https://www.xiaohongshu.com/explore", headers=headers, timeout=10)
            return resp.status_code < 500
        except Exception:
            return False
