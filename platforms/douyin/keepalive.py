from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.douyin")


class DouyinKeepAlive(KeepAliveStrategy):
    """抖音保活策略 - 通过 profile/self API 验证 Cookie 有效性"""

    def platform(self) -> str:
        return "douyin"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        cookie_str = (credential or {}).get("cookie", "")
        if not cookie_str:
            return False
        try:
            from curl_cffi import requests as curlf
            s = curlf.Session()
            for item in cookie_str.split(";"):
                item = item.strip()
                if "=" in item:
                    k, v = item.split("=", 1)
                    try: s.cookies.set(k.strip(), v.strip(), domain=".douyin.com")
                    except: pass
            ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            r = s.get("https://www.douyin.com/aweme/v1/web/user/profile/self/",
                     params={"device_platform": "webapp", "aid": "6383"},
                     headers={"User-Agent": ua, "Referer": "https://www.douyin.com/"},
                     impersonate="chrome131", timeout=10)
            data = r.json()
            user = data.get("user") or {}
            if data.get("status_code") == 0 and user.get("nickname"):
                logger.info("抖音创作者后台账号 %s keepalive 正常 nickname=%s",
                           account_id, user.get("nickname", ""))
                return True
            logger.warning("抖音创作者后台账号 %s keepalive 失效 status=%s",
                          account_id, data.get("status_code"))
            return False
        except ImportError:
            logger.warning("抖音 keepalive 需要 curl_cffi")
            return False
        except Exception as e:
            logger.warning("抖音创作者后台账号 %s keepalive 异常: %s", account_id, e)
            return False


class DouyinFrontKeepAlive(KeepAliveStrategy):
    """抖音前台搜索保活 — 通过 profile/self 验证登录态。"""

    def platform(self) -> str:
        return "douyin_front"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        cookie_str = (credential or {}).get("cookie", "")
        if not cookie_str:
            return False
        try:
            from curl_cffi import requests as curlf
            s = curlf.Session()
            for item in cookie_str.split(";"):
                item = item.strip()
                if "=" in item:
                    k, v = item.split("=", 1)
                    try: s.cookies.set(k.strip(), v.strip(), domain=".douyin.com")
                    except: pass
            ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            r = s.get("https://www.douyin.com/aweme/v1/web/user/profile/self/",
                     params={"device_platform": "webapp", "aid": "6383"},
                     headers={"User-Agent": ua, "Referer": "https://www.douyin.com/"},
                     impersonate="chrome131", timeout=10)
            data = r.json()
            if data.get("status_code") == 0 and data.get("user", {}).get("nickname"):
                logger.info("抖音前台账号 %s keepalive 正常", account_id)
                return True
            logger.warning("抖音前台账号 %s keepalive 失效 status=%s", account_id, data.get("status_code"))
            return False
        except ImportError:
            logger.warning("抖音 keepalive 需要 curl_cffi")
            return False
        except Exception as e:
            logger.warning("抖音前台账号 %s keepalive 异常: %s", account_id, e)
            return False
