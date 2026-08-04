"""小红书 API 客户端：纯 HTTP 直连 + Spider_XHS 签名。

设计思路：
1. httpx.AsyncClient 发送所有 API 请求，不再依赖浏览器页面交互
2. 签名由 SignatureGenerator 通过 Python → Node.js 子进程 → Spider_XHS JS 生成
3. 若 Node.js 不可用，降级为 Playwright 浏览器页面执行 JS（Sandbox 环境）
4. Cookie 由 CookieManager 统一管理
5. 若 HTTP 请求返回非 200 或 code != 0，自动降级为导航+拦截方案
6. 所有解析逻辑（字段映射、数量格式化）保持不变
"""
from __future__ import annotations

import asyncio
import json
import random

import httpx

from .config import XHS_API_URL, XHS_BASE_URL
from .cookie_manager import cookie_manager
from .signature import signature_generator

# 小红书部分接口返回 HTTP 461 但 JSON code 仍为 0
_OK_HTTP_STATUSES = {200, 461}


def _generate_search_id() -> str:
    """生成搜索 ID（格式同 Spider_XHS）。"""
    import hashlib, time
    ts = str(int(time.time() * 1000))
    md5 = hashlib.md5(ts.encode()).hexdigest()
    return f"{md5[:5]}{ts}"


class XHSClient:
    """封装对小红书 API 的请求。

    使用 httpx + Spider_XHS 签名头进行纯 HTTP API 调用。
    Node.js 子进程为签名主引擎，Playwright 浏览器为签名降级方案。
    """

    def __init__(self, _bm=None, *, cookies: list[dict] | None = None, cookie_str: str = ""):
        # _bm 参数保留兼容，实际不再直接使用
        self._http = None
        self._cookies_override = cookies
        self._cookie_str_override = cookie_str or ""

    async def _get_http(self) -> httpx.AsyncClient:
        """获取或创建 httpx 客户端。"""
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0),
                follow_redirects=True,
            )
        return self._http

    async def close(self):
        """关闭 httpx 客户端。"""
        if self._http:
            await self._http.aclose()
            self._http = None

    # ── Cookie / a1 ──

    def _effective_cookies(self) -> list[dict]:
        if self._cookies_override:
            return self._cookies_override
        if not cookie_manager.exists:
            cookie_manager.load()
        return cookie_manager.cookies

    def _effective_cookie_str(self) -> str:
        if self._cookie_str_override:
            return self._cookie_str_override
        if not cookie_manager.cookie_str:
            cookie_manager.load()
        return cookie_manager.cookie_str

    def _get_a1(self) -> str:
        """从 Cookie 中提取 a1 值。"""
        for c in self._effective_cookies():
            if c.get("name") == "a1":
                return c.get("value", "")
        cookie_str = self._effective_cookie_str()
        if cookie_str and "a1=" in cookie_str:
            for part in cookie_str.replace("; ", ";").split(";"):
                part = part.strip()
                if part.startswith("a1="):
                    return part[3:]
        return ""

    def _cookies_dict(self) -> dict[str, str]:
        """Cookie 列表 → dict。"""
        return {c.get("name"): c.get("value", "") for c in self._effective_cookies()}

    # ── 核心请求 ──

    async def _request(
        self,
        api_path: str,
        method: str = "POST",
        data: dict | None = None,
        params: dict | None = None,
        check_code: bool = True,
    ) -> dict | None:
        """核心请求方法：签名 + HTTP 直连，失败降级为导航方案。

        check_code: 是否检查响应 code == 0（部分 API 用 1000 表示成功）
        流程：
        1. 从 CookieManager 获取 a1
        2. SignatureGenerator 生成 x-s/x-t/x-s-common 等签名头
        3. httpx 发送请求
        4. 成功（200 + code==0）→ 返回 JSON
        5. 失败 → 降级到 _request_by_navigation
        """
        # 准备序列化 data
        data_str = ""
        if data and method != "GET":
            data_str = json.dumps(data, separators=(",", ":"), ensure_ascii=False)

        # GET 请求签名需要将 params 拼接到 API 路径中
        import urllib.parse
        sign_api = api_path
        if method == "GET" and params:
            qs = urllib.parse.urlencode(
                {k: "" if v is None else v for k, v in params.items()},
                doseq=True,
            )
            sign_api = f"{api_path}?{qs}"

        a1 = self._get_a1()
        headers = await signature_generator.generate_headers(
            sign_api, data_str, a1, method
        )
        cookies = self._cookies_dict()

        try:
            http = await self._get_http()
            url = f"{XHS_API_URL}{api_path}"

            if method == "GET":
                resp = await http.get(url, headers=headers, cookies=cookies, params=params)
            else:
                resp = await http.post(
                    url,
                    headers=headers,
                    cookies=cookies,
                    content=data_str if data_str else None,
                )

            if resp.status_code not in _OK_HTTP_STATUSES:
                return await self._request_by_navigation(
                    api_path, method, data, params
                )

            result = resp.json()
            if result and (result.get("code") == 0 or not check_code):
                return result

            # code != 0 → 降级
            return await self._request_by_navigation(api_path, method, data, params)
        except Exception:
            return await self._request_by_navigation(api_path, method, data, params)

    async def _request_by_navigation(
        self,
        api_path: str,
        method: str = "POST",  # noqa: ARG002
        data: dict | None = None,
        params: dict | None = None,
    ) -> dict | None:
        """降级方案：导航到页面，从 SSR __INITIAL_STATE__ 提取数据。

        小红书搜索 API 的 HTTP 返回 code≠0 时降级到此方案。
        搜索笔记的数据在 SSR 的 __INITIAL_STATE__.search.feeds._rawValue 里。
        其他走 XHR 拦截。
        """
        from .browser import browser_manager as bm

        page = None
        try:
            page = await bm.new_page()
            await bm.inject_cookies(self._effective_cookies())

            nav_url = self._api_to_nav_url(api_path, data, params)
            api_pat = self._api_to_pattern(api_path)

            await page.goto(
                nav_url,
                wait_until="domcontentloaded",
                timeout=30000,
            )
            # 等待页面完全渲染，SSR 数据在 networkidle 后可用
            try:
                await page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            await asyncio.sleep(5)

            # 搜索端点：从 SSR __INITIAL_STATE__ 提取
            if "/search/" in api_path:
                is_user_search = "usersearch" in api_path
                if is_user_search:
                    # 用户搜索：搜 __INITIAL_STATE__.search.userLists
                    result = await page.evaluate("""() => {
                        const s = window.__INITIAL_STATE__;
                        if (!s || !s.search) return null;
                        const search = s.search;
                        let users = [];
                        // 尝试从 userLists 获取
                        if (search.userLists && search.userLists._rawValue) {
                            users = search.userLists._rawValue;
                        }
                        return {code: 0, data: {users: users, has_more: false}};
                    }""")
                else:
                    # 笔记搜索：从 feeds._rawValue 提取
                    result = await page.evaluate("""() => {
                        const s = window.__INITIAL_STATE__;
                        if (!s || !s.search) return null;
                        const search = s.search;
                        let feeds = [];
                        if (search.feeds && search.feeds._rawValue) {
                            feeds = search.feeds._rawValue;
                        }
                        // 格式化为 API 响应兼容格式
                        const items = feeds.map(f => ({
                            model_type: f.modelType || 'note',
                            id: f.id || '',
                            note_card: f.noteCard || {},
                            xsec_token: f.xsecToken || '',
                        }));
                        const has_more = search.hasMore && search.hasMore._rawValue;
                        return {
                            code: 0,
                            data: {items: items, has_more: !!has_more}
                        };
                    }""")
                return result

            # 用户信息端点：从 SSR __INITIAL_STATE__.user 提取
            if api_path in ("/api/sns/web/v2/user/me", "/api/sns/web/v1/user/otherinfo"):
                result = await page.evaluate("""() => {
                    const s = window.__INITIAL_STATE__;
                    if (!s || !s.user) return null;
                    const u = s.user;
                    // 支持 Vue ref 和 plain object
                    const raw = u.userInfo || u.user || u;
                    const info = raw._rawValue || raw;
                    if (!info || !info.user_id) return null;
                    return {
                        code: 0,
                        data: {
                            user_id: info.user_id,
                            nickname: info.nickname || '',
                            avatar: info.avatar || '',
                            fans: info.fans || 0,
                            follow: info.follow || 0,
                            notes: info.notes || 0,
                            ip_location: info.ip_location || '',
                        }
                    };
                }""")
                if result:
                    return result

            # 用户作品端点：SSR __INITIAL_STATE__.user.notes
            if "/user_posted" in api_path:
                result = await page.evaluate("""() => {
                    const s = window.__INITIAL_STATE__;
                    if (!s || !s.user) return null;
                    const userData = s.user;
                    const notes = (userData.notes && userData.notes._rawValue) || userData.notes || [];
                    if (!notes.length) return null;
                    return {
                        code: 0,
                        data: {items: notes, has_more: true, cursor: ''}
                    };
                }""")
                if result:
                    return result

            # 兜底：拦截 XHR 响应（原逻辑）
            async with page.expect_response(
                lambda r, p=api_pat: p in r.url,
                timeout=25000,
            ) as resp_info:
                await page.goto(
                    nav_url,
                    wait_until="domcontentloaded",
                    timeout=30000,
                )

            response = await resp_info.value
            nav_result = await response.json()
            return nav_result if nav_result and nav_result.get("code") == 0 else None
        except Exception:
            return None
        finally:
            if page:
                await page.close()

    # ── URL 映射（降级用） ──

    @staticmethod
    def _api_to_nav_url(
        api_path: str, data: dict | None, params: dict | None
    ) -> str:
        """API 路径 → 前端页面 URL。"""
        base = XHS_BASE_URL
        if "/search/" in api_path:
            keyword = (data or {}).get("keyword", "")
            return (
                f"{base}/search_result?keyword={keyword}"
                "&source=web_search_result_notes"
            )
        if "/feed" in api_path:
            note_id = (
                (data or {}).get("source_note_id")
                or (params or {}).get("note_id", "")
            )
            xsec_token = (
                (data or {}).get("xsec_token")
                or (params or {}).get("xsec_token", "")
            )
            return (
                f"{base}/explore/{note_id}"
                f"?xsec_token={xsec_token}&xsec_source=pc_feed"
            )
        if "/comment/" in api_path:
            note_id = (params or {}).get("note_id", "")
            xsec_token = (params or {}).get("xsec_token", "")
            return (
                f"{base}/explore/{note_id}"
                f"?xsec_token={xsec_token}&xsec_source=pc_feed"
            )
        if "/user/otherinfo" in api_path or "/user_posted" in api_path:
            uid = (
                (params or {}).get("target_user_id")
                or (params or {}).get("user_id", "")
            )
            return f"{base}/user/profile/{uid}"
        return base

    @staticmethod
    def _api_to_pattern(api_path: str) -> str:
        return api_path

    # ── 公开 API ──

    async def search_notes(
        self,
        keyword: str,
        sort: str = "general",
        page: int = 1,
        note_type: int = 0,
        time_range: int = 0,
    ) -> list[dict]:
        """搜索笔记（支持多维过滤）。

        sort: general / popularity_descending / time_descending /
              comment_descending / collect_descending
        note_type: 0=不限, 1=视频, 2=图文
        time_range: 0=不限, 1=一天内, 2=一周内, 3=半年内
        """
        data = {
            "keyword": keyword,
            "page": page,
            "page_size": 20,
            "search_id": _generate_search_id(),
            "sort": sort,
            "note_type": note_type,
            "ext_flags": [],
            "geo": "",
            "image_formats": ["jpg", "webp", "avif"],
        }
        result = await self._request("/api/sns/web/v1/search/notes", data=data)
        if not result:
            return []
        items = result.get("data", {}).get("items", [])
        return [
            self._parse_search_item(item)
            for item in items
            if item.get("model_type") == "note"
        ]

    async def search_users(self, keyword: str, page: int = 1) -> list[dict]:
        """搜索用户。"""
        import hashlib, time
        ts = str(int(time.time() * 1000))
        request_id = f"{ts}-{int(float(ts) * random.random()) % 0x7ffffffe}"

        data = {
            "search_user_request": {
                "keyword": keyword,
                "page": page,
                "page_size": 20,
                "search_id": _generate_search_id(),
                "biz_type": "web_search_user",
                "request_id": str(int(time.time() * 1000)) + str(random.randint(100, 999)),
            }
        }
        result = await self._request(
            "/api/sns/web/v1/search/usersearch",
            data=data,
            check_code=False,
        )
        if not result:
            return []
        items = result.get("data", {}).get("users", [])
        return [
            {
                "user_id": u.get("id", ""),
                "nickname": u.get("name", ""),
                "avatar": u.get("image", ""),
                "desc": u.get("sub_title", ""),
                "followers": _parse_count(u.get("fans", 0)),
                "notes": int(u.get("note_count", 0) or 0),
            }
            for u in items
            if u.get("id")
        ]

    async def get_note_detail(
        self, note_id: str, xsec_token: str
    ) -> dict | None:
        """获取笔记详情。"""
        data = {
            "source_note_id": note_id,
            "image_formats": ["jpg", "webp", "avif"],
            "extra": {"need_body_topic": 1},
            "xsec_source": "pc_feed",
            "xsec_token": xsec_token,
        }
        result = await self._request("/api/sns/web/v1/feed", data=data)
        if not result:
            return None
        items = result.get("data", {}).get("items", [])
        if not items:
            return None
        note_card = {}
        for item in items:
            if item.get("model_type") == "note":
                note_card = item.get("note_card", {}) or {}
                break
        if not note_card:
            return None
        return self._parse_note_detail(note_card, note_id)

    async def get_comments(
        self, note_id: str, xsec_token: str
    ) -> list[dict]:
        """获取笔记评论。"""
        params = {
            "note_id": note_id,
            "xsec_token": xsec_token,
            "cursor": "",
            "top_comment_id": "",
            "image_formats": "jpg,webp,avif",
        }
        result = await self._request(
            "/api/sns/web/v2/comment/page",
            method="GET",
            params=params,
        )
        if not result:
            return await self._get_comments_by_nav(note_id, xsec_token)
        comments = result.get("data", {}).get("comments", [])
        return [self._parse_comment(c) for c in comments]

    async def _get_comments_by_nav(
        self, note_id: str, xsec_token: str
    ) -> list[dict]:
        """降级方案：导航到笔记页 + 滚动加载评论。"""
        from .browser import browser_manager as bm

        page = None
        try:
            page = await bm.new_page()
            await bm.inject_cookies(self._effective_cookies())
            url = (
                f"{XHS_BASE_URL}/explore/{note_id}"
                f"?xsec_token={xsec_token}&xsec_source=pc_feed"
            )
            # 先加载 feed
            async with page.expect_response(
                lambda r: "/api/sns/web/v1/feed" in r.url,
                timeout=25000,
            ):
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)
            # 滚动触发评论加载
            async with page.expect_response(
                lambda r: "/api/sns/web/v2/comment/page" in r.url,
                timeout=15000,
            ) as ci:
                await page.evaluate(
                    "window.scrollTo(0, document.body.scrollHeight)"
                )
            cr = await ci.value
            data = await cr.json()
            if not data or data.get("code") != 0:
                return []
            comments = data.get("data", {}).get("comments", [])
            return [self._parse_comment(c) for c in comments]
        except Exception:
            return []
        finally:
            if page:
                await page.close()

    async def get_user_info(self, user_id: str) -> dict | None:
        """获取用户主页信息。"""
        result = await self._request(
            "/api/sns/web/v1/user/otherinfo",
            method="GET",
            params={"target_user_id": user_id},
        )
        if not result:
            return None
        user_data = result.get("data", {})
        basic = user_data.get("basic_info", {}) or {}
        if not basic:
            return None
        interactions = user_data.get("interactions", []) or []
        followers = 0
        following = 0
        for i in interactions:
            ct = int(i.get("count", 0))
            if i.get("type") == "fans":
                followers = ct
            elif i.get("type") == "follows":
                following = ct
        return {
            "user_id": user_id,
            "nickname": basic.get("nickname", ""),
            "avatar": basic.get("images", ""),
            "desc": basic.get("desc", ""),
            "followers": followers,
            "following": following,
            "notes": 0,
        }

    async def get_self_info(self) -> dict | None:
        """获取当前登录(自己)账号资料：user_id / 昵称 / 粉丝数 / 关注数。"""
        me = await self._request("/api/sns/web/v2/user/me", method="GET", check_code=False)
        if not me or not me.get("data"):
            return None
        d = me["data"]
        uid = d.get("user_id", "") or d.get("userId", "")
        is_guest = d.get("guest") is True
        followers = following = interaction = 0
        nickname = d.get("nickname", "")
        avatar = d.get("images", "")
        desc = d.get("desc", "")

        if not is_guest:
            info = await self._request("/api/sns/web/v1/user/selfinfo", method="GET", check_code=False)
            if info and info.get("data"):
                for i in info["data"].get("interactions", []) or []:
                    ct = _parse_count(i.get("count", 0))
                    t = i.get("type")
                    if t == "fans":
                        followers = ct
                    elif t == "follows":
                        following = ct
                    elif t == "interaction":
                        interaction = ct
            elif uid:
                profile = await self.get_user_info(uid)
                if profile:
                    followers = profile.get("followers", 0)
                    following = profile.get("following", 0)
                    nickname = profile.get("nickname") or nickname
                    avatar = profile.get("avatar") or avatar
                    desc = profile.get("desc") or desc

        return {
            "user_id": uid,
            "guest": is_guest,
            "red_id": d.get("red_id", ""),
            "nickname": nickname,
            "avatar": avatar,
            "desc": desc,
            "gender": d.get("gender"),
            "followers": followers,
            "following": following,
            "interaction": interaction,
        }

    async def get_user_notes(self, user_id: str, cursor: str = "") -> dict:
        """获取用户发布的笔记列表（含分页信息）。

        Returns:
            {"notes": [...], "has_more": bool, "cursor": str}
        """
        params = {
            "num": "30",
            "cursor": cursor,
            "user_id": user_id,
            "image_formats": "jpg,webp,avif",
            "xsec_token": "",
            "xsec_source": "",
        }
        result = await self._request(
            "/api/sns/web/v1/user_posted",
            method="GET",
            params=params,
        )
        if not result:
            return {
                "notes": [],
                "has_more": False,
                "cursor": "",
                "error": "user_posted API 无响应，请确认 Cookie 已完整登录（非游客态 guest）",
            }
        data = result.get("data") or {}
        items = data.get("notes") or []
        notes = []
        for item in items:
            note_id = item.get("note_id") or item.get("id") or ""
            if not note_id:
                continue
            cover = item.get("cover", {}) or {}
            interact = item.get("interact_info", {}) or {}
            xsec = item.get("xsec_token", "")
            cover_url = (
                cover.get("url", "")
                or cover.get("url_pre", "")
                or cover.get("url_default", "")
                or ""
            )
            url = f"{XHS_BASE_URL}/explore/{note_id}"
            if xsec:
                url += f"?xsec_token={xsec}&xsec_source=pc_user"
            notes.append({
                "note_id": note_id,
                "title": item.get("display_title", "") or item.get("title", ""),
                "type": item.get("type", ""),
                "cover": cover_url,
                "cover_url": cover_url,
                "note_url": url,
                "url": url,
                "liked_count": _parse_count(interact.get("liked_count", 0)),
                "collected_count": _parse_count(interact.get("collected_count", 0)),
                "comment_count": _parse_count(interact.get("comment_count", 0)),
                "likes": _parse_count(interact.get("liked_count", 0)),
                "xsec_token": xsec,
            })
        return {
            "notes": notes,
            "has_more": data.get("has_more", False),
            "cursor": data.get("cursor", ""),
        }

    # ── 内部解析 ──

    @staticmethod
    def _parse_search_item(item: dict) -> dict:
        card = item.get("note_card", {}) or {}
        user = card.get("user", {}) or {}
        interact = card.get("interact_info", {}) or {}
        cover = card.get("cover", {}) or {}
        return {
            "note_id": item.get("id", card.get("note_id", "")),
            "title": card.get("display_title", "") or card.get("title", "") or "",
            "type": card.get("type", ""),
            "desc": card.get("desc", "")[:100] if card.get("desc") else "",
            "cover": cover.get("url_pre", "") or cover.get("url_default", "") or "",
            "author_id": user.get("user_id", ""),
            "author_name": user.get("nickname", "") or user.get("nick_name", ""),
            "likes": _parse_count(interact.get("liked_count", 0)),
            "xsec_token": item.get("xsec_token", ""),
        }

    @staticmethod
    def _parse_note_detail(card: dict, note_id: str) -> dict:
        user = card.get("user", {}) or {}
        interact = card.get("interact_info", {}) or {}
        images = []
        for img in card.get("image_list", []) or []:
            info_list = img.get("info_list", []) or img.get("infoList", []) or []
            if info_list:
                images.append(info_list[-1].get("url", ""))
            else:
                images.append(
                    img.get("url", "") or img.get("original", "") or ""
                )
        images = [u for u in images if u]
        video = card.get("video", {}) or {}
        video_url = None
        if video:
            stream = video.get("media", {}).get("stream", {}) or {}
            # 遍历各码流（h264 > h265 > av1 > h266），取首个 master_url
            for codec in ("h264", "h265", "av1", "h266"):
                streams = stream.get(codec, [])
                if streams:
                    url = streams[0].get("master_url", "")
                    if url:
                        video_url = url
                        break
        tags = [
            t.get("name", "")
            for t in (card.get("tag_list", []) or [])
            if t.get("name")
        ]
        return {
            "note_id": card.get("note_id", note_id),
            "title": card.get("title", ""),
            "desc": card.get("desc", ""),
            "type": card.get("type", ""),
            "images": images,
            "video_url": video_url,
            "author_id": user.get("user_id", ""),
            "author_name": user.get("nickname", ""),
            "author_avatar": user.get("avatar", ""),
            "likes": _parse_count(interact.get("liked_count", 0)),
            "collects": _parse_count(interact.get("collected_count", 0)),
            "comments_count": _parse_count(interact.get("comment_count", 0)),
            "tags": tags,
        }

    @staticmethod
    def _parse_comment(comment: dict) -> dict:
        user_info = comment.get("user_info", {}) or {}
        return {
            "comment_id": comment.get("id", ""),
            "user_name": user_info.get("nickname", ""),
            "content": comment.get("content", ""),
            "likes": _parse_count(
                comment.get("like_count", 0) or comment.get("likes", 0)
            ),
            "create_time": comment.get("create_time", "")
            or comment.get("time", ""),
            "replies": [],
        }


def _parse_count(value) -> int:
    """解析数量字段（数字或带单位的字符串，如 '1.2万'）。"""
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return 0
        if "万" in value:
            try:
                return int(float(value.replace("万", "")) * 10000)
            except ValueError:
                return 0
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def create_client(_bm=None) -> XHSClient:
    return XHSClient(_bm)


