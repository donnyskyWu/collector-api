from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.douyin")


class DouyinKeepAlive(KeepAliveStrategy):
    """抖音保活策略 - 通过请求首页探测 Cookie 有效性"""

    def platform(self) -> str:
        return "douyin"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            import requests as rq
            from .endpoints import DOUYIN_DOMAIN
            cookie = credential.get("cookie", "")
            if not cookie:
                return False
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36"
                ),
                "Cookie": cookie,
                "Accept": "text/html",
            }
            resp = rq.get(DOUYIN_DOMAIN, headers=headers, timeout=10, allow_redirects=True)
            if "验证" in resp.text[:500] or resp.status_code >= 500:
                logger.warning("账号 %s Cookie 可能失效 (status=%d)", account_id, resp.status_code)
                return False
            logger.debug("账号 %s 探活成功", account_id)
            return True
        except Exception:
            logger.debug("账号 %s 探活异常", account_id, exc_info=True)
            return False
