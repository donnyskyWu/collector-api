#!/usr/bin/env python3
"""
快手创作者后台数据采集工具（需要浏览器环境）

使用 Playwright 启动浏览器，通过创作者后台 Cookie 认证，
自动获取粉丝统计、作品列表等创作者后台数据。

依赖：pip install playwright
      playwright install chromium
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from uuid import uuid4

logger = logging.getLogger("collector.kuaishou")

# ── Cookie 持久化 ───────────────────────────────────

COOKIE_FILE = os.environ.get(
    "KUAI_SHOU_COOKIE_FILE",
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "kuaishou_cookies.json"),
)


def _load_cookies_from_file() -> list:
    """从文件加载持久化的 Cookie"""
    if not os.path.exists(COOKIE_FILE):
        return []
    try:
        with open(COOKIE_FILE) as f:
            data = json.load(f)
        return data.get("cookies", [])
    except (json.JSONDecodeError, KeyError):
        return []


def _cookies_to_str(cookies: list) -> str:
    """将 Cookie 列表转为请求头格式"""
    items = []
    for c in cookies:
        if c.get("name") and c.get("value"):
            items.append(f"{c['name']}={c['value']}")
    return "; ".join(items)


def _resolve_cookie_str(env_cookie: str = "") -> str:
    """
    解析 Cookie，优先级：参数 > 环境变量 > 持久化文件
    返回 Cookie 字符串
    """
    if env_cookie:
        return env_cookie
    env_val = os.environ.get("KUAI_SHOU_INTERNAL_COOKIE", "")
    if env_val:
        return env_val
    cookies = _load_cookies_from_file()
    if cookies:
        _check_cookie_expiry(cookies)
        return _cookies_to_str(cookies)
    return ""


def _check_cookie_expiry(cookies: list):
    """检查 Cookie 过期时间，提前提醒（仅在非单例模式时有效）"""
    import time as _time
    now = _time.time()
    for c in cookies:
        name = c.get("name", "")
        exp = c.get("expires")
        if name == "kuaishou.web.cp.api_st" and exp and exp > 0:
            remaining_days = (exp - now) / 86400
            if remaining_days < 0:
                logger.warning("保存的 Cookie 已过期，使用扫码登录可续期")
            return  # api_st 有效或已过期，不再检查
    # session cookie（expires<=0）说明已通过扫码登录获得新鲜会话
    # 无需提醒


# ── 统一响应壳 ────────────────────────────────────────────




def _err(code: int, msg: str) -> dict:
    return {
        "code": code,
        "message": msg,
        "data": None,
        "request_id": f"req_{uuid4().hex[:12]}",
        "timestamp": int(datetime.now().timestamp() * 1000),
    }


# ── Cookie ────────────────────────────────────────────────

COOKIE_STR = _resolve_cookie_str()

# ── 单例浏览器（解决 api_st 会话 Cookie 续期） ──
# api_st 是会话级 Cookie，浏览器关闭即过期。
# 首次调用内部 API 时创建浏览器，之后复用，永不关闭。

_GLOBAL_BROWSER = None
_GLOBAL_CONTEXT = None
_PLAYWRIGHT = None


async def _get_or_create_browser(headless: bool = True):
    """获取或创建全局单例浏览器

    P0-4: 全局变量赋值移到 try 全部成功之后,
    避免 chromium.launch 失败时 _PLAYWRIGHT 已设但 _GLOBAL_BROWSER=None 导致下次再启动新进程
    """
    global _GLOBAL_BROWSER, _GLOBAL_CONTEXT, _PLAYWRIGHT
    if _GLOBAL_BROWSER is not None:
        return _GLOBAL_BROWSER, _GLOBAL_CONTEXT

    from playwright.async_api import async_playwright
    p = None
    b = None
    ctx = None
    try:
        p = await async_playwright().start()
        b = await p.chromium.launch(headless=headless)
        ctx = await b.new_context()

        # 一次性设置所有 Cookie (避免 N 次 RTT)
        cookies = _load_cookies_from_file()
        if cookies:
            try:
                await ctx.add_cookies(cookies)
            except Exception as e:
                logger.warning("部分 cookie 注入失败: %s", e)

        # 加载页面激活会话
        page = await ctx.new_page()
        try:
            await page.goto("https://cp.kuaishou.com/profile", wait_until="networkidle", timeout=30000)
        except Exception:
            pass
        await page.close()

        # P0-4: 全部成功后原子性赋值全局变量
        _PLAYWRIGHT = p
        _GLOBAL_BROWSER = b
        _GLOBAL_CONTEXT = ctx
        logger.info("快手单例浏览器已就绪")
        return _GLOBAL_BROWSER, _GLOBAL_CONTEXT
    except Exception as e:
        # P0-4: 失败时清理已创建的资源,不留半成品
        if ctx:
            try: await ctx.close()
            except: pass
        if b:
            try: await b.close()
            except: pass
        if p:
            try: await p.stop()
            except: pass
        if isinstance(e, NotImplementedError):
            raise RuntimeError(
                "Playwright 浏览器启动失败：Windows 需 ProactorEventLoop（请通过 app.main 启动 collector）"
            ) from e
        raise


def _parse_cookies(cookie_str: str) -> list:
    """将 Cookie 字符串解析为 Playwright 格式"""
    if not cookie_str:
        return []
    cookies = []
    for item in cookie_str.split(";"):
        item = item.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            cookies.append({"name": k, "value": v, "domain": ".kuaishou.com", "path": "/"})
    return cookies


# ── 内部 API 路径 ────────────────────────────────────────

API_PATHS = {
    # 粉丝统计（2.3.1）
    "follower_stats": "/rest/cp/creator/pc/home/infoV2",
    "user_info": "/rest/cp/creator/pc/home/userInfo",
    # 粉丝属性（补充）
    "fans_property": "/rest/v2/creator/pc/analysis/user/fans/property",
    # 作品列表（2.3.3）
    "video_list": "/rest/cp/creator/analysis/pc/home/photo/list",
    "video_list_v2": "/rest/cp/works/v2/video/pc/home/photo/list",
    "photo_list": "/rest/cp/creator/analysis/pc/photo/list",
    # 作品详细数据（2.3.4）
    "author_overview": "/rest/cp/creator/analysis/pc/home/author/overview",
    "traffic_source": "/rest/cp/creator/analysis/pc/author/traffic/source",
    # 额外
    "comment_list": "/rest/cp/creator/pc/home/commentList",
    "income": "/rest/cp/creator/pc/home/income",
}


# ── 内部 API 客户端 ─────────────────────────────────────


class KuaishouInternalClient:
    """
    快手创作者后台 API 客户端。

    通过 Playwright 启动浏览器，用 Cookie 登录后，
    通过页面加载自动触发带签名的 API 请求。
    """

    def __init__(self, cookie_str: str = None, headless: bool = True):
        self.cookie_str = cookie_str or COOKIE_STR
        self.headless = headless
        self._browser = None
        self._context = None
        self._page = None
        self._responses = {}

    async def _ensure_browser(self):
        """启动浏览器并登录（优先复用全局单例浏览器）"""
        if self._page is not None:
            return

        # 使用全局单例浏览器（api_st 永不过期）
        browser, ctx = await _get_or_create_browser(headless=self.headless)
        self._browser = browser
        self._context = ctx

        # 注入本账号 Cookie（单例浏览器默认不含账号登录态，须按账号注入）
        if self.cookie_str:
            try:
                await self._context.add_cookies(_parse_cookies(self.cookie_str))
            except Exception as e:
                logger.warning("注入快手账号 cookie 失败: %s", e)

        self._page = await self._context.new_page()

        # 监听所有 API 响应
        async def capture_response(response):
            url = str(response.url)
            if "/rest/" in url:
                try:
                    body = await response.text()
                    if body.startswith("{"):
                        self._responses[url] = json.loads(body)
                except:
                    pass

        self._page.on("response", lambda r: asyncio.ensure_future(capture_response(r)))

    async def _load_page(self, path: str = "/profile"):
        """加载页面并等待 API 请求完成"""
        await self._ensure_browser()
        self._responses.clear()
        url = f"https://cp.kuaishou.com{path}"
        try:
            await self._page.goto(url, wait_until="networkidle", timeout=30000)
            await asyncio.sleep(2)
        except Exception as e:
            # 超时不影响，大部分 API 已返回
            pass
        # 页面加载后保存最新 Cookie（自动续期辅助字段）
        await self._save_cookies()

    def _find_response(self, path_contains: str) -> dict:
        """在缓存的响应中查找匹配的 API"""
        for url, data in self._responses.items():
            if path_contains in url:
                return data
        return None

    async def _save_cookies(self):
        """保存浏览器最新 Cookie 到文件（自动续期）"""
        if not self._context:
            return
        try:
            cookies = await self._context.cookies()
            ks = [c for c in cookies if 'kuaishou' in c.get('domain', '')]
            if ks:
                os.makedirs(os.path.dirname(COOKIE_FILE), exist_ok=True)
                with open(COOKIE_FILE, "w") as f:
                    # P1-9: 统一 UTC
                    json.dump({"saved_at": datetime.now(timezone.utc).isoformat(), "cookies": ks}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    async def close(self):
        """关闭当前页面（不关浏览器，全局浏览器保持运行）"""
        if self._page:
            await self._page.close()
        self._page = None

    # ── 1. 粉丝统计 ──────────────────────────────────
    # 对齐文档 2.3.1 获取抖音粉丝统计

    async def get_follower_stats(self) -> dict:
        """
        获取粉丝统计数据。
        对应：GET /internal/kuaishou/follower-stats
        """
        await self._load_page("/profile")

        # infoV2 提供粉丝数
        info = self._find_response("home/infoV2")
        user_info = self._find_response("home/userInfo")

        if not info and not user_info:
            # 等几秒再试
            await asyncio.sleep(2)
            info = self._find_response("home/infoV2")
            user_info = self._find_response("home/userInfo")

        data = info.get("data") if info and info.get("result") == 1 else {}
        user_data = user_info.get("data", {}).get("coreUserInfo", {}) if user_info and user_info.get("result") == 1 else {}

        fans_cnt = data.get("fansCnt", user_data.get("fansNum", 0))
        like_cnt = data.get("likeCnt", 0)
        follow_cnt = data.get("followCnt", 0)
        user_name = data.get("userName", user_data.get("userName", ""))
        user_id = data.get("userId", user_data.get("userId", 0))

        return {
            "total_followers": fans_cnt,
            "new_followers_today": 0,        # 快手 API 不提供当日新增
            "unfollowed_today": 0,            # 快手 API 不提供当日掉粉
            "net_growth_today": 0,
            "total_likes": like_cnt,
            "total_following": follow_cnt,
            "user_name": user_name,
            "user_id": str(user_id),
            "stat_date": datetime.now().strftime("%Y-%m-%d"),
        }

    # ── 2. 粉丝列表 ──────────────────────────────────
    # 对齐文档 2.3.2 获取抖音粉丝列表

    async def get_follower_list(self, cursor: str = "", page_size: int = 20) -> dict:
        """
        获取粉丝列表。
        对应：GET /internal/kuaishou/follower-list
        """
        # 粉丝属性（粉丝画像数据）
        await self._load_page("/statistics/user/fans")
        fans = self._find_response("fans/property")
        # 注意：快手创作者后台目前没有直接提供粉丝列表 API
        # fans/property 提供的是粉丝画像（性别、年龄分布等）

        fans_data = fans.get("data") if fans and fans.get("result") == 1 else {}

        return {
            "total": 0,
            "cursor": "",
            "followers": [],
            "fans_property": fans_data,
        }

    # ── 3. 作品列表 ──────────────────────────────────
    # 对齐文档 2.3.3 获取抖音短视频列表

    async def get_video_list(self, cursor: str = "", page_size: int = 20) -> dict:
        """
        获取作品列表。
        加载创作者后台作品管理页 /article/manage/video。
        对应：GET /internal/kuaishou/video-list
        """
        await self._load_page("/article/manage/video")

        # 作品管理页 API（含 /home/ 路径变体）
        photo_list = (
            self._find_response("works/v2/video/pc/home/photo/list")
            or self._find_response("works/v2/video/pc/photo/list")
            or self._find_response("photo/list")
        )

        items = []
        total = 0

        if photo_list and photo_list.get("result") == 1 and photo_list.get("data"):
            d = photo_list["data"]
            items = d.get("list", [])
            total = d.get("total", 0)

        # 转换为统一格式（对齐文档 2.3.3）
        videos = []
        for item in items:
            videos.append({
                "photo_id": item.get("workId", ""),
                "title": item.get("title", ""),
                "description": item.get("title", ""),
                "cover_url": item.get("publishCoverUrl", ""),
                "publish_time": self._ts_to_str(item.get("uploadTime", 0)),
                "duration": item.get("durationSecond", 0),
                "play_count": self._num(item.get("playCount", 0)),
                "like_count": self._num(item.get("likeCount", 0)),
                "comment_count": self._num(item.get("commentCount", 0)),
                "share_count": 0,
                "user_name": item.get("userName", ""),
                "publish_status": item.get("publishStatus"),
            })

        return {
            "total": total,
            "cursor": cursor or "",
            "videos": videos,
        }

    # ── 4. 作品详细数据 ──────────────────────────────
    # 对齐文档 2.3.4 获取抖音短视频详细数据

    async def get_video_stats(self, video_url: str = "", photo_id: str = "") -> dict:
        """
        获取作品详细数据（播放、点赞、转发、评论等）。
        加载作品管理页，从作品列表中匹配指定作品。
        对应：GET /internal/kuaishou/video-stats
        """
        await self._load_page("/article/manage/video")

        # 从作品管理页的 API 响应中找目标作品
        photo_list = (
            self._find_response("works/v2/video/pc/home/photo/list")
            or self._find_response("works/v2/video/pc/photo/list")
            or self._find_response("photo/list")
        )
        target = None
        items = []

        if photo_list and photo_list.get("result") == 1 and photo_list.get("data"):
            items = photo_list["data"].get("list", [])

        # 按 photo_id 匹配（优先）或取第一条
        if photo_id:
            for item in items:
                if item.get("workId") == photo_id:
                    target = item
                    break
        elif not target and items:
            target = items[0]

        if not target:
            return {
                "video_id": photo_id or "",
                "title": "",
                "play_count": 0,
                "like_count": 0,
                "share_count": 0,
                "comment_count": 0,
                "collect_count": 0,
                "stat_date": datetime.now().strftime("%Y-%m-%d"),
            }

        return {
            "video_id": target.get("workId", ""),
            "title": target.get("title", ""),
            "play_count": self._num(target.get("playCount", 0)),
            "like_count": self._num(target.get("likeCount", 0)),
            "share_count": 0,
            "comment_count": self._num(target.get("commentCount", 0)),
            "collect_count": 0,
            "stat_date": datetime.now().strftime("%Y-%m-%d"),
            "user_name": target.get("userName", ""),
            "cover_url": target.get("publishCoverUrl", ""),
            "duration": target.get("durationSecond", 0),
            "publish_time": self._ts_to_str(target.get("uploadTime", 0)),
            "publish_status": target.get("publishStatus"),
        }

    # ── 辅助方法 ─────────────────────────────────────

    @staticmethod
    def _num(v):
        if isinstance(v, (int, float)):
            return v
        if isinstance(v, str):
            try:
                return int(v.replace(",", "").replace("万", "")) * (10000 if "万" in v else 1)
            except:
                return 0
        return 0

    @staticmethod
    def _ts_to_str(ts_ms):
        if not ts_ms:
            return ""
        return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _get_cover(photo):
        covers = photo.get("coverUrls") or []
        return covers[0].get("url", "") if covers else photo.get("coverUrl", "")


# ── CLI ───────────────────────────────────────────────────


def _main():
    if not COOKIE_STR:
        print("❌ 需要设置 KUAI_SHOU_INTERNAL_COOKIE 环境变量")
        print("   从浏览器 F12 → Application → Cookies → cp.kuaishou.com 复制 Cookie")
        sys.exit(1)

    import sys

    if len(sys.argv) < 2:
        print("用法:")
        print("  python3 kuaishou_internal.py follower-stats")
        print("  python3 kuaishou_internal.py video-list")
        print("  python3 kuaishou_internal.py video-stats")
        sys.exit(1)

    cmd = sys.argv[1]

    async def run():
        client = KuaishouInternalClient()
        try:
            match cmd:
                case "follower-stats":
                    result = await client.get_follower_stats()
                case "video-list":
                    result = await client.get_video_list()
                case "video-stats":
                    result = await client.get_video_stats()
                case _:
                    print(f"未知命令: {cmd}")
                    return
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            await client.close()

    asyncio.run(run())


if __name__ == "__main__":
    _main()
