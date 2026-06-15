from __future__ import annotations

import random
import time
from typing import Any

import requests
from .session import get_cookie_string


from functools import reduce
from hashlib import md5
import urllib.parse


# B站 wbi 签名置换表（固定不变）
_mixinKeyEncTab = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52
]


import asyncio

import httpx



# B站 wbi 签名置换表（固定不变）
_mixinKeyEncTab = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52
]


class BilibiliClient:
    """B站 API 异步 HTTP 客户端（httpx）"""

    BASE_URL = "https://api.bilibili.com"
    PASSPORT_URL = "https://passport.bilibili.com"

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    def __init__(self, cookie: str | None = None, min_delay: float = 3.0):
        self._client = httpx.AsyncClient(
            headers=self.HEADERS,
            timeout=httpx.Timeout(20.0, connect=10.0),
        )
        self._cookie = cookie or get_cookie_string()
        if self._cookie:
            self._client.headers["Cookie"] = self._cookie
        self._min_delay = min_delay
        self._last_request = 0.0
        self._cache: dict[str, tuple[float, object]] = {}

    async def _rate_limit(self):
        elapsed = time.time() - self._last_request
        if elapsed < self._min_delay:
            await asyncio.sleep(self._min_delay - elapsed)
        self._last_request = time.time()

    WBI_PATHS = ("/x/space/", "/x/web-interface/search/type")

    async def _request(self, path: str, params: dict[str, Any] | None = None,
                       max_retries: int = 5,
                       base_url: str | None = None) -> dict | list:
        base = base_url or self.BASE_URL
        url = f"{base}{path}"
        last_error = None
        # 自动 wbi 签名（仅对需要签名的端点）
        signed_params = dict(params or {})
        if any(path.startswith(p) for p in self.WBI_PATHS):
            try:
                await self._ensure_wbi_keys()
                if self._wbi_keys:
                    signed_params = self._sign_wbi(signed_params)
            except Exception:
                pass
        for attempt in range(max_retries):
            await self._rate_limit()
            try:
                resp = await self._client.get(url, params=signed_params)
            except httpx.RequestError as e:
                last_error = e
                await asyncio.sleep((attempt + 1) * 2)
                continue
            if resp.status_code == 412:
                delay = 5 + random.uniform(1, 4)
                await asyncio.sleep(delay)
                last_error = Exception(f"HTTP 412 (attempt {attempt + 1})")
                continue
            if resp.status_code != 200:
                raise Exception(f"HTTP {resp.status_code}: {resp.text[:200]}")
            try:
                data = resp.json()
            except Exception as e:
                raise Exception(f"JSON 解析失败: {e}") from e
            code = data.get("code", 0)
            if code == 0:
                return data.get("data", data)
            # -799 = 请求过于频繁，-412 = 风控
            if code in (-412, -799):
                # 限流：等待 60 秒再重试（B站限流窗口约 1 分钟），最多重试 3 次
                if code == -799:
                    delay = 60 + random.uniform(0, 5)
                    await asyncio.sleep(delay)
                else:
                    delay = min(5 * (attempt + 1) + random.uniform(1, 4), 20)
                    await asyncio.sleep(delay)
                last_error = Exception(f"code={code}: {data.get('message','')}")
                continue
            raise Exception(f"API 错误 code={code}: {data.get('message','')}")
        raise Exception(f"请求失败（已重试 {max_retries} 次）: {last_error}")

    # ═══════════════════════════════════════════════════════
    # wbi 签名
    # ═══════════════════════════════════════════════════════

    _wbi_keys: dict | None = None
    _wbi_keys_fetched_at: float = 0.0

    async def _ensure_wbi_keys(self):
        """从 nav API 获取 wbi img_key 和 sub_key，缓存 1 天"""
        now = time.time()
        if self._wbi_keys and now - self._wbi_keys_fetched_at < 86400:
            return self._wbi_keys
        try:
            resp = await self._client.get(f"{self.BASE_URL}/x/web-interface/nav")
            data = resp.json()
            wbi_img = data.get("data", {}).get("wbi_img", {})
            img_url = wbi_img.get("img_url", "")
            sub_url = wbi_img.get("sub_url", "")
            if not img_url or not sub_url:
                raise Exception("nav 响应中未包含 wbi_img 数据")
            img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
            sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
            self._wbi_keys = {"img_key": img_key, "sub_key": sub_key}
            self._wbi_keys_fetched_at = now
            return self._wbi_keys
        except Exception as e:
            if self._wbi_keys:
                return self._wbi_keys
            raise Exception(f"获取 wbi keys 失败: {e}")

    def _sign_wbi(self, params: dict | None = None) -> dict:
        """对请求参数进行 wbi 签名，返回含 w_rid/wts 的参数字典"""
        keys = self._wbi_keys
        if not keys:
            # 如果 keys 未获取，则无法签名——调用方应确保先调用 _ensure_wbi_keys
            raise Exception("wbi keys 未初始化")
        mixin_key = self._get_mixin_key(keys["img_key"], keys["sub_key"])
        signed = dict(params or {})
        signed["wts"] = int(time.time())
        signed = dict(sorted(signed.items()))
        filtered = {}
        for k, v in signed.items():
            sv = str(v)
            filtered[k] = "".join(c for c in sv if c not in "!'()*")
        query = urllib.parse.urlencode(filtered)
        w_rid = md5((query + mixin_key).encode()).hexdigest()
        filtered["w_rid"] = w_rid
        return filtered

    @staticmethod
    def _get_mixin_key(img_key: str, sub_key: str) -> str:
        """根据置换表生成 32 位 mixin key"""
        orig = img_key + sub_key
        return reduce(lambda s, i: s + orig[i], _mixinKeyEncTab, "")[:32]

    # ═══════════════════════════════════════════════════════
    # 扫码登录
    # ═══════════════════════════════════════════════════════

    async def login_generate_qrcode(self) -> dict:
        """生成扫码登录二维码（含反爬参数）"""
        return await self._request(
            "/x/passport-login/web/qrcode/generate",
            base_url=self.PASSPORT_URL,
            params={
                "source": "main-fe-header",
                "go_url": "https://www.bilibili.com/",
                "web_location": "333.1007",
            },
        )

    async def login_poll(self, qrcode_key: str) -> tuple[str, str | None, dict | None, str | None]:
        """轮询扫码状态"""
        raw_resp = await self._client.get(
            f"{self.PASSPORT_URL}/x/passport-login/web/qrcode/poll",
            params={"qrcode_key": qrcode_key},
        )
        if raw_resp.status_code != 200:
            return "failed", None, None, f"HTTP {raw_resp.status_code}"
        data = raw_resp.json()
        if data.get("code") != 0:
            return "failed", None, None, data.get("message", "")
        poll_data = data.get("data", {})
        poll_code = poll_data.get("code", -1)
        if poll_code == 86101:
            return "pending", None, None, "等待扫码"
        elif poll_code == 86090:
            return "scanned", None, None, "已扫码，请在手机上确认"
        elif poll_code == 86038:
            return "expired", None, None, "二维码已过期"
        elif poll_code == 0:
            # 从 httpx cookie jar 提取 cookie（而非手动解析 header）
            cookies = {c.name: c.value for c in self._client.cookies.jar
                       if c.domain.endswith("bilibili.com")}
            if not cookies:
                cookies = {c.name: c.value for c in self._client.cookies.jar}
            cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
            if not cookie_str:
                return "failed", None, None, "未获取到 Cookie"
            user_info = await self._get_user_info(cookie_str)
            return "confirmed", cookie_str, user_info, "登录成功"
        else:
            return "failed", None, None, poll_data.get("message", f"未知状态 {poll_code}")

    async def _get_user_info(self, cookie_str: str | None = None) -> dict | None:
        """通过 nav 接口获取登录用户信息"""
        try:
            headers = dict(self._client.headers)
            if cookie_str:
                self._client.headers["Cookie"] = cookie_str
            nav = await self._client.get(f"{self.BASE_URL}/x/web-interface/nav")
            self._client.headers.clear()
            self._client.headers.update(headers)
            if nav.status_code == 200:
                nd = nav.json()
                if nd.get("code") == 0:
                    ndata = nd["data"]
                    return {
                        "mid": ndata.get("mid"),
                        "name": ndata.get("uname"),
                        "face": ndata.get("face"),
                        "level": ndata.get("level_info", {}).get("current_level", 0),
                    }
        except Exception:
            pass
        return None

    # ═══════════════════════════════════════════════════════
    # 用户空间（发布列表）
    # ═══════════════════════════════════════════════════════

    async def get_user_videos(self, mid: int, pn: int = 1, ps: int = 30) -> dict:
        """获取用户的投稿视频列表"""
        params = {
            "mid": mid, "pn": pn, "ps": min(ps, 50),
            "order": "pubdate",
        }
        return await self._request("/x/space/arc/search", params, max_retries=4)

    async def get_self_info(self) -> dict | None:
        """获取当前登录用户的信息"""
        return await self._get_user_info()

    async def get_user_info(self, mid: int) -> dict:
        """获取指定用户的空间信息"""
        return await self._request("/x/space/acc/info", {"mid": mid})

    # ═══════════════════════════════════════════════════════
    # 公开 API
    # ═══════════════════════════════════════════════════════

    async def get_popular(self) -> list[dict]:
        data = await self._request("/x/web-interface/popular")
        return data.get("list", []) if isinstance(data, dict) else data

    async def get_video_detail(self, bvid: str | None = None,
                               aid: int | None = None) -> dict:
        params = {}
        if bvid:
            params["bvid"] = bvid
        elif aid:
            params["aid"] = aid
        else:
            raise ValueError("必须提供 bvid 或 aid")
        cache_key = bvid or f"aid_{aid}"
        now = time.time()
        if cache_key in self._cache:
            expire_at, data = self._cache[cache_key]
            if now < expire_at:
                return data  # type: ignore
        data = await self._request("/x/web-interface/view", params)
        self._cache[cache_key] = (now + 60, data)
        return data  # type: ignore

    async def search_user(self, keyword: str, page: int = 1) -> dict:
        return await self._request("/x/web-interface/search/type", {
            "search_type": "bili_user", "keyword": keyword, "page": page,
        })

    async def search_videos(self, keyword: str, page: int = 1,
                            page_size: int = 20) -> dict:
        return await self._request("/x/web-interface/search/type", {
            "search_type": "video", "keyword": keyword,
            "page": page, "page_size": min(page_size, 50),
        })

    async def get_related_videos(self, bvid: str) -> list[dict]:
        return await self._request("/x/web-interface/archive/related", {"bvid": bvid})

    async def get_video_tags(self, bvid: str) -> list[dict]:
        return await self._request("/x/tag/archive/tags", {"bvid": bvid})

    async def get_popular_series_list(self) -> list[dict]:
        data = await self._request("/x/web-interface/popular/series/list")
        if isinstance(data, dict):
            return data.get("list", [])
        return data  # type: ignore

    async def get_reply_count(self, aid: int) -> dict:
        return await self._request("/x/v2/reply/count", {"type": 1, "oid": aid})

    async def get_player_info(self, bvid: str, cid: int) -> dict:
        return await self._request("/x/player/v2", {"bvid": bvid, "cid": cid})

    async def get_playurl(self, bvid: str, cid: int, qn: int = 80) -> dict:
        return await self._request("/x/player/playurl", {
            "bvid": bvid, "cid": cid, "qn": qn,
            "fnver": 0, "fnval": 4048, "fourk": 1,
        })

    async def get_page_list(self, bvid: str) -> list[dict]:
        return await self._request("/x/player/pagelist", {"bvid": bvid})

    async def fetch_subtitle_json(self, url: str) -> list[dict]:
        if not url:
            return []
        if url.startswith("//"):
            url = "https:" + url
        try:
            resp = await self._client.get(url)
            if resp.status_code == 200:
                return resp.json().get("body", [])
        except Exception:
            pass
        return []

    def clear_cache(self):
        self._cache.clear()

    async def close(self):
        await self._client.aclose()
