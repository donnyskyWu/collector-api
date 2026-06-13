from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.douyin_live")


class DouyinLiveKeepAlive(KeepAliveStrategy):
    def platform(self) -> str:
        return "douyin_live"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            import requests as rq
            cookie = credential.get("cookie", "")
            if not cookie:
                return False
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Cookie": cookie,
            }
            resp = rq.get("https://anchor.douyin.com/anchor/review", headers=headers, timeout=10, allow_redirects=True)
            if resp.status_code >= 500 or "login" in resp.url.lower():
                return False
            return True
        except Exception:
            return False
