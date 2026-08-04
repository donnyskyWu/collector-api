"""抖音数据采集 API 路由 — 对齐《自媒体运营平台API规范文档v1.0》"""

from __future__ import annotations
import logging
import time as time_module
from typing import Any
import json

from fastapi import APIRouter, Header, Query, Body

from app.models.common import ApiResponse, CursorPage, OffsetPage, ok
from app.core.exceptions import ParamError, RestrictedError, UpstreamError, AuthError, NotFoundError
from app.core.account.registry import get_registry
from .client import request as douyin_request, _guardian
from .endpoints import USER_PROFILE, USER_POST, USER_FOLLOWING, USER_FOLLOWER, DOUYIN_DOMAIN
from .models import (
    ApiResponse as OldApiResponse,  # no longer used for envelope
    AccountInfo, AccountDetail, CookieLoginRequest, CookieLoginResponse,
    FollowerItem, FollowerListResponse, HealthResponse,
    RefreshCookieRequest, UserProfile, VideoItem, VideoListResponse, VideoStatsResponse,
    # Spec-aligned models
    VideoListSpecItem, VideoStatsSpecItem, FollowerStatsResponse,
    FollowerListSpecItem, ParseVideoResponse, VideoDownloadResponse,
)

logger = logging.getLogger("douyin.router")

# 抖音 guardian 共用 client._guardian（抖音限速宽松: 10/min）

# ─── Routers ────────────────────────────────────────────
internal_router = APIRouter(prefix="/api/v1/internal/douyin", tags=["抖音-内部"])
external_router = APIRouter(prefix="/api/v1/external/douyin", tags=["抖音-外部"])


# ═══════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════




def _resolve_account(account_id: str) -> dict:
    """从注册表获取账号信息，不存在则抛 404"""
    registry = get_registry()
    info = registry.get(account_id)
    if not info:
        raise NotFoundError("账号不存在")
    return info


def _looks_like_sec_uid(value: str) -> bool:
    """抖音 sec_uid 通常为 MS4wLjABAAAA 前缀的长字符串，区别于短 numeric unique_id。"""
    v = (value or "").strip()
    return len(v) >= 32 and v.startswith("MS4wLjAB")


def _persist_sec_uid(account_id: str, identity: dict, sec_uid: str) -> str:
    if not sec_uid:
        return ""
    identity = dict(identity or {})
    identity["sec_uid"] = sec_uid
    get_registry().update_identity(account_id, identity)
    return sec_uid


def _fetch_sec_uid_from_self_profile(account_id: str, identity: dict) -> str:
    """通过 profile/self API 获取当前 Cookie 对应账号的 sec_uid（不依赖 HTML 渲染）。"""
    from .endpoints import USER_PROFILE_SELF
    try:
        data = douyin_request(account_id, USER_PROFILE_SELF, {})
        user = data.get("user", {})
        sec_uid = user.get("sec_uid", "")
        return _persist_sec_uid(account_id, identity, sec_uid)
    except Exception:
        logger.debug("账号 %s profile/self 获取 sec_uid 失败", account_id, exc_info=True)
        return ""


def _get_sec_uid(account_id: str, info: dict) -> str:
    """获取 sec_uid：注册表 identity → profile/self API → 首页 HTML 兜底。"""
    import json
    registry = get_registry()
    identity = json.loads(info.get("identity", "{}"))
    sec_uid = (identity.get("sec_uid") or "").strip()
    if sec_uid:
        return sec_uid
    # OA 等上游可能写入 external_account_id（运营粘贴 sec_uid 到平台账号 ID）
    ext = (identity.get("external_account_id") or "").strip()
    if _looks_like_sec_uid(ext):
        return _persist_sec_uid(account_id, identity, ext)
    sec_uid = _fetch_sec_uid_from_self_profile(account_id, identity)
    if sec_uid:
        return sec_uid
    # 首页 HTML 提取（抖音已 JS 渲染，通常不可用，保留作最后兜底）
    from app.core.crypto import decrypt_credential
    try:
        cred = decrypt_credential(info.get("credential", "{}"))
    except Exception:
        cred = {}
    cookie = cred.get("cookie", "")
    if not cookie:
        return ""
    import requests as rq
    import re
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36"
        ),
        "Cookie": cookie,
        "Accept": "text/html",
    }
    try:
        resp = rq.get(DOUYIN_DOMAIN, headers=headers, timeout=10)
        match = re.search(r'secUid":"([-\w]+)"', resp.text)
        if match:
            return _persist_sec_uid(account_id, identity, match.group(1))
    except Exception:
        pass
    return ""


def _parse_user_list(data: dict, key: str = "followers") -> tuple[list[dict], bool, int]:
    items = data.get(key, [])
    has_more = data.get("has_more", 0) != 0
    cursor = data.get("max_cursor") or data.get("cursor") or data.get("offset", 0)
    if isinstance(cursor, str):
        cursor = int(cursor) if cursor.isdigit() else 0
    return items, has_more, cursor


# ═══════════════════════════════════════════════════════
# 系统
# ═══════════════════════════════════════════════════════

@internal_router.get("/health")
async def health():
    """健康检查"""
    accounts = get_registry().list_by_platform("douyin")
    return ok(data={
        "status": "ok", "version": "1.0.0",
        "accounts": len(accounts),
    })


# ═══════════════════════════════════════════════════════
# 认证 (保留，但路由归到 internal/douyin)
# ═══════════════════════════════════════════════════════

@internal_router.post("/auth/cookie")
async def login_with_cookie(req: CookieLoginRequest):
    """导入 Cookie 登录抖音"""
    cookie = req.cookie.strip()
    if not cookie or "sessionid" not in cookie:
        raise ParamError("Cookie 缺少 sessionid，请检查")
    registry = get_registry()
    identity = {"sec_uid": ""}
    account_id = registry.create("douyin", {"cookie": cookie}, identity=identity, nickname=req.nickname or "")
    nickname = req.nickname or ""
    sec_uid = ""
    try:
        info = registry.get(account_id)
        sec_uid = _get_sec_uid(account_id, info)
        from .client import request
        from .endpoints import USER_PROFILE_SELF
        data = request(account_id, USER_PROFILE_SELF, {})
        user = data.get("user", {})
        nickname = user.get("nickname", nickname)
        sec_uid = sec_uid or user.get("sec_uid", "")
        if sec_uid:
            registry.update_identity(account_id, {"sec_uid": sec_uid})
        registry.update_credential(account_id, {"cookie": cookie})
    except Exception:
        logger.warning("账号 %s 首次登录获取资料失败", account_id)
        nickname = nickname or account_id[:12]

    return ok(data={
        "account_id": account_id,
        "nickname": nickname,
        "sec_uid": sec_uid,
        "status": "active",
    })


@internal_router.get("/auth/sessions")
async def list_sessions():
    """列出所有已登录账号"""
    accounts = get_registry().list_by_platform("douyin")
    return ok(data=[{
        "account_id": a["account_id"],
        "nickname": a.get("nickname", ""),
        "status": a.get("status", "active"),
        "created_at": a.get("created_at", ""),
    } for a in accounts])


# ═══════════════════════════════════════════════════════
# 账号管理
# ═══════════════════════════════════════════════════════

@internal_router.get("/accounts")
async def accounts_list():
    """列表所有已登录账号"""
    accounts = get_registry().list_by_platform("douyin")
    return ok(data=[{
        "account_id": a["account_id"],
        "nickname": a.get("nickname", ""),
        "status": a.get("status", "active"),
    } for a in accounts])


@internal_router.get("/accounts/{account_id}")
async def account_detail(account_id: str):
    """获取单个账号详情"""
    info = _resolve_account(account_id)
    return ok(data={
        "account_id": account_id,
        "nickname": info.get("nickname", ""),
        "status": info.get("status", "active"),
        "created_at": info.get("created_at", ""),
    })


@internal_router.post("/accounts/{account_id}/refresh")
async def account_refresh(account_id: str, req: RefreshCookieRequest):
    """刷新账号 Cookie"""
    info = _resolve_account(account_id)
    registry = get_registry()
    registry.update_credential(account_id, {"cookie": req.cookie.strip()})
    registry.mark_active(account_id)
    _guardian.reset(account_id)
    return ok(data={"message": "Cookie 已更新"})


@internal_router.post("/accounts/{account_id}/reset-circuit-break")
async def reset_circuit_break(account_id: str):
    """手动重置熔断状态"""
    _guardian.reset(account_id)
    return ok(data={"message": "熔断已重置"})


@internal_router.delete("/accounts/{account_id}")
async def account_delete(account_id: str):
    """删除账号"""
    registry = get_registry()
    if not registry.delete(account_id):
        raise NotFoundError("账号不存在")
    _guardian.reset(account_id)
    return ok(data={"message": "已删除"})


# ═══════════════════════════════════════════════════════
# 用户资料 (保留增强)
# ═══════════════════════════════════════════════════════

@internal_router.get("/accounts/{account_id}/profile")
async def user_profile(account_id: str):
    """获取账号资料"""
    info = _resolve_account(account_id)
    sec_uid = _get_sec_uid(account_id, info)
    if not sec_uid:
        return ok(data={
            "nickname": info.get("nickname", ""),
            "sec_uid": "",
            "follower_count": 0,
        })
    try:
        data = douyin_request(account_id, USER_PROFILE, {"sec_user_id": sec_uid})
    except RuntimeError as e:
        raise UpstreamError(str(e))
    user = data.get("user", {})
    # Persist nickname and sec_uid back to registry (matches original behavior)
    registry = get_registry()
    nickname = user.get("nickname", info.get("nickname", ""))
    if sec_uid and sec_uid != json.loads(info.get("identity", "{}")).get("sec_uid", ""):
        identity = {"sec_uid": sec_uid}
        registry.update_identity(account_id, identity)
    if nickname and nickname != info.get("nickname", ""):
        registry.update_nickname(account_id, nickname)
    return ok(data={
        "nickname": nickname,
        "sec_uid": sec_uid,
        "avatar": (user.get("avatar_larger", {}) or {}).get("url_list", [""])[0],
        "follower_count": user.get("follower_count", 0),
        "following_count": user.get("following_count", 0),
        "total_favorited": user.get("total_favorited", 0),
        "aweme_count": user.get("aweme_count", 0),
        "signature": user.get("signature", ""),
        "ip_location": user.get("ip_location", ""),
    })


# ═══════════════════════════════════════════════════════
# 文档 2.3.3 视频列表 (Internal)
# ═══════════════════════════════════════════════════════

@internal_router.get("/video-list")
async def video_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: int = Query(0, description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取抖音账号已发布的短视频列表 (文档 2.3.3)"""
    info = _resolve_account(account_id)
    sec_uid = _get_sec_uid(account_id, info)
    if not sec_uid:
        raise ParamError("无法获取 sec_uid")
    try:
        data = douyin_request(account_id, USER_POST, {
            "sec_user_id": sec_uid,
            "max_cursor": cursor,
            "count": min(page_size, 50),
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))
    aweme_list = data.get("aweme_list", [])
    has_more = data.get("has_more", 0) != 0
    new_cursor = data.get("max_cursor", 0)
    items = []
    for aweme in aweme_list:
        stat = aweme.get("statistics", {})
        video = aweme.get("video", {})
        items.append(VideoListSpecItem(
            video_id=str(aweme.get("aweme_id", "")),
            title=aweme.get("desc", ""),
            description=aweme.get("desc", ""),
            publish_time=str(aweme.get("create_time", 0)),
            video_url=f"https://www.douyin.com/video/{aweme.get('aweme_id', '')}",
            cover_url=(video.get("cover", {}) or {}).get("url_list", [""])[0],
            duration=video.get("duration", 0),
            item_id=str(aweme.get("aweme_id", "")),
            play_count=stat.get("play_count", 0),
            like_count=stat.get("digg_count", 0),
            share_count=stat.get("share_count", 0),
            comment_count=stat.get("comment_count", 0),
            collect_count=stat.get("collect_count", 0),
        ))
    return ok(data={
        "total": len(items),
        "cursor": str(new_cursor) if isinstance(new_cursor, int) else "",
        "has_more": has_more,
        "videos": [i.model_dump() for i in items],
    })


# ═══════════════════════════════════════════════════════
# 文档 2.3.4 视频详情 (Internal)
# ═══════════════════════════════════════════════════════

@internal_router.get("/video-stats")
async def video_stats(
    account_id: str = Query(..., description="账号ID"),
    video_url: str = Query("", description="短视频URL"),
    item_id: str = Query("", description="抖音ItemID"),
):
    """采集单条短视频的播放/点赞/转发等数据 (文档 2.3.4)"""
    if not video_url and not item_id:
        raise ParamError("video_url 或 item_id 至少提供一个")
    _resolve_account(account_id)
    aweme_id = item_id
    if video_url and not aweme_id:
        aweme_id = video_url.rstrip("/").split("/")[-1]
    if not aweme_id:
        raise ParamError("无法解析视频 ID")
    try:
        from .endpoints import POST_DETAIL
        data = douyin_request(account_id, POST_DETAIL, {"aweme_id": aweme_id})
    except RuntimeError as e:
        raise UpstreamError(str(e))
    match = data.get("aweme_detail") or {}
    if not match:
        raise NotFoundError("未找到该视频")
    stat = match.get("statistics", {})
    return ok(data={
        "video_id": str(match.get("aweme_id", "")),
        "title": match.get("desc", ""),
        "play_count": stat.get("play_count", 0),
        "like_count": stat.get("digg_count", 0),
        "share_count": stat.get("share_count", 0),
        "comment_count": stat.get("comment_count", 0),
        "collect_count": stat.get("collect_count", 0),
        "stat_date": "",
    })


# ═══════════════════════════════════════════════════════
# 文档 2.3.1 粉丝统计 (Internal, 受限)
# ═══════════════════════════════════════════════════════

@internal_router.get("/follower-stats")
async def follower_stats(
    account_id: str = Query(..., description="账号ID"),
):
    """获取抖音粉丝统计 — 总数从公开接口获取，当日新增/掉粉依赖创作者后台"""
    info = _resolve_account(account_id)
    sec_uid = _get_sec_uid(account_id, info)
    if not sec_uid:
        raise ParamError("无法获取 sec_uid")
    try:
        data = douyin_request(account_id, USER_PROFILE, {"sec_user_id": sec_uid})
    except RuntimeError as e:
        raise UpstreamError(str(e))
    user = data.get("user", {})
    return ok(data={
        "total_followers": user.get("follower_count", 0),
        "new_followers_today": None,
        "unfollowed_today": None,
        "net_growth_today": None,
        "stat_date": "",
        "_restricted": ["new_followers_today", "unfollowed_today", "net_growth_today"],
        "_restricted_note": "这些指标依赖创作者后台数据通道，当前未接入",
    })


# ═══════════════════════════════════════════════════════
# 文档 2.3.2 粉丝列表 (Internal)
# ═══════════════════════════════════════════════════════

@internal_router.get("/follower-list")
async def follower_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: int = Query(0, description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取抖音粉丝列表 (文档 2.3.2)"""
    info = _resolve_account(account_id)
    sec_uid = _get_sec_uid(account_id, info)
    if not sec_uid:
        raise ParamError("无法获取 sec_uid")
    try:
        data = douyin_request(account_id, USER_FOLLOWER, {
            "sec_user_id": sec_uid,
            "max_cursor": cursor,
            "min_cursor": 0,
            "count": min(page_size, 50),
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))
    items_list, has_more, new_cursor = _parse_user_list(data, "followers")
    items = [
        FollowerListSpecItem(
            follower_id=u.get("sec_uid", ""),
            nickname=u.get("nickname", ""),
            avatar_url=(u.get("avatar_larger", {}) or {}).get("url_list", [""])[0],
            open_id=u.get("sec_uid", ""),
            follow_time=0,
        ) for u in items_list
    ]
    return ok(data={
        "total": len(items),
        "cursor": str(new_cursor),
        "has_more": has_more,
        "followers": [i.model_dump() for i in items],
    })


# ═══════════════════════════════════════════════════════
# 增强: 视频统计汇总
# ═══════════════════════════════════════════════════════

@internal_router.get("/accounts/{account_id}/videos/stats")
async def user_video_stats(account_id: str, count: int = 50):
    """获取账号视频统计数据汇总 (增强)"""
    info = _resolve_account(account_id)
    sec_uid = _get_sec_uid(account_id, info)
    if not sec_uid:
        raise ParamError("无法获取 sec_uid")
    total_plays = total_likes = total_comments = total_shares = total_collects = 0
    cursor = 0
    all_videos = []
    for _ in range(5):
        try:
            data = douyin_request(account_id, USER_POST, {
                "sec_user_id": sec_uid,
                "max_cursor": cursor,
                "count": min(count, 50),
            })
        except RuntimeError:
            break
        aweme_list = data.get("aweme_list", [])
        if not aweme_list:
            break
        all_videos.extend(aweme_list)
        if not data.get("has_more"):
            break
        cursor = data.get("max_cursor", 0)
    for aweme in all_videos:
        stat = aweme.get("statistics", {})
        total_plays += stat.get("play_count", 0)
        total_likes += stat.get("digg_count", 0)
        total_comments += stat.get("comment_count", 0)
        total_shares += stat.get("share_count", 0)
        total_collects += stat.get("collect_count", 0)
    n = len(all_videos)
    return ok(data={
        "total_videos": n,
        "total_plays": total_plays,
        "total_likes": total_likes,
        "total_comments": total_comments,
        "total_shares": total_shares,
        "total_collects": total_collects,
        "avg_plays": round(total_plays / n, 1) if n else 0.0,
        "avg_likes": round(total_likes / n, 1) if n else 0.0,
    })


# ═══════════════════════════════════════════════════════
# 增强: 关注列表
# ═══════════════════════════════════════════════════════

@internal_router.get("/accounts/{account_id}/following")
async def user_following(account_id: str, offset: int = 0, count: int = 20):
    """获取账号的关注列表 (增强)"""
    info = _resolve_account(account_id)
    sec_uid = _get_sec_uid(account_id, info)
    if not sec_uid:
        raise ParamError("无法获取 sec_uid")
    try:
        data = douyin_request(account_id, USER_FOLLOWING, {
            "sec_user_id": sec_uid,
            "offset": offset,
            "count": min(count, 50),
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))
    items_list, has_more, cursor = _parse_user_list(data, "followings")
    items = [
        FollowerItem(
            sec_uid=u.get("sec_uid", ""),
            nickname=u.get("nickname", ""),
            avatar=(u.get("avatar_larger", {}) or {}).get("url_list", [""])[0] if isinstance(u.get("avatar_larger"), dict) else "",
            follower_count=u.get("follower_count", 0),
            following_count=u.get("following_count", 0),
            total_favorited=u.get("total_favorited", 0),
            signature=u.get("signature", ""),
        ) for u in items_list
    ]
    return ok(data={
        "total": len(items),
        "has_more": has_more,
        "items": [i.model_dump() for i in items],
    })


# ═══════════════════════════════════════════════════════
# 外部: user-profile / user-videos / search (竞品)
# ═══════════════════════════════════════════════════════

@external_router.get("/user-profile")
async def ext_user_profile(
    sec_uid: str = Query(..., description="抖音 sec_uid（MS4wLjAB...）"),
):
    """获取外部竞品抖音账号资料"""
    from .external_api import get_user_profile as _profile, resolve_sec_uid
    try:
        uid = resolve_sec_uid(sec_uid)
        return ok(data=_profile(uid))
    except ValueError as e:
        raise ParamError(str(e))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/user-videos")
async def ext_user_videos(
    sec_uid: str = Query(..., description="抖音 sec_uid"),
    cursor: str = Query("0", description="分页游标"),
    page_size: int = Query(20, ge=1, le=50),
):
    """获取外部竞品抖音账号作品列表"""
    from .external_api import get_user_videos as _videos, resolve_sec_uid
    try:
        uid = resolve_sec_uid(sec_uid)
        return ok(data=_videos(uid, cursor=cursor, page_size=page_size))
    except ValueError as e:
        raise ParamError(str(e))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/search-video")
async def ext_search_video(
    keyword: str = Query(..., description="搜索关键词"),
    cursor: str = Query("0", description="分页游标"),
    page_size: int = Query(10, ge=1, le=20),
    account_id: str = Query("", description="可选：使用账号池中的登录态"),
):
    """关键词搜索抖音视频（账号池 + Playwright 签名引擎）"""
    from .search_service import get_search_service
    try:
        offset = int(cursor) if str(cursor).strip() else 0
    except ValueError:
        offset = 0
    page_size = min(max(page_size, 1), 20)
    result = await get_search_service().run(keyword, offset, page_size, preferred_id=account_id)
    if result.get("code") != 0:
        raise UpstreamError(result.get("message", "抖音搜索失败"))
    return ok(data=result["data"])


@external_router.get("/search-user")
async def ext_search_user(
    keyword: str = Query(..., description="搜索关键词"),
    cursor: str = Query("0", description="分页游标"),
    page_size: int = Query(10, ge=1, le=20),
    account_id: str = Query("", description="可选：使用账号池中的登录态"),
):
    """关键词搜索抖音账号（账号池）"""
    from .search_service import get_search_service
    try:
        offset = int(cursor) if str(cursor).strip() else 0
    except ValueError:
        offset = 0
    page_size = min(max(page_size, 1), 20)
    result = await get_search_service().run_search_user(keyword, offset, page_size, preferred_id=account_id)
    if result.get("code") != 0:
        raise UpstreamError(result.get("message", "抖音搜索失败"))
    return ok(data=result["data"])


# ═══════════════════════════════════════════════════════
# douyin_front Cookie 导入
# ═══════════════════════════════════════════════════════

@internal_router.post("/login/cookie-front",
    summary="导入 Cookie 登录抖音前台（搜索用）",
    description="从浏览器 F12 → Application → Cookies → www.douyin.com 完整复制 Cookie 后导入。"
                "导入后自动探活。")
async def login_cookie_front(cookie: str = Header(..., alias="X-Douyin-Cookie")):
    """导入抖音前台（www.douyin.com）Cookie，用于搜索 API"""
    required = ["sessionid", "sid_tt"]
    missing = [k for k in required if k not in cookie]
    if missing:
        raise ParamError(
            f"Cookie 缺少必填字段: {', '.join(missing)}。"
            f"请在浏览器 F12 → Application → Cookies → www.douyin.com 完整复制后重试。"
        )

    reg = get_registry()
    account_id = reg.create("douyin_front", {"cookie": cookie}, nickname="抖音搜索")

    try:
        from curl_cffi import requests as curlf
        s = curlf.Session()
        for item in cookie.split(";"):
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
            reg.mark_active(account_id)
            return ok(data={
                "account_id": account_id,
                "nickname": user["nickname"],
                "message": "抖音搜索 Cookie 导入成功",
            })
    except Exception:
        pass

    reg.mark_relogin_needed(account_id)
    return ok(data={
        "account_id": account_id,
        "message": "Cookie 已入库但探活失败，请确认 Cookie 未过期。",
    })


# ═══════════════════════════════════════════════════════
# 外部: parse-video (文档 3.2.1)
# ═══════════════════════════════════════════════════════

@external_router.get("/parse-video")
async def parse_video(
    video_url: str = Query(..., description="抖音短视频URL"),
):
    """根据短视频URL获取视频元数据 (文档 3.2.1)"""
    # 从 URL 提取 aweme_id
    import re
    aweme_id = ""
    m = re.search(r'/video/(\d+)', video_url)
    if m:
        aweme_id = m.group(1)
    if not aweme_id:
        raise ParamError("无法从URL解析视频ID")
    try:
        from .endpoints import POST_DETAIL
        from .abogus import sign_params
        from .external_api import DEFAULT_UA, _get_cookie
        from .http_transport import http_get_json
        ua = DEFAULT_UA
        params = {"aweme_id": aweme_id, "aid": "6383", "device_platform": "webapp"}
        a_bogus = sign_params(params, ua)
        params["a_bogus"] = a_bogus
        headers = {
            "User-Agent": ua,
            "Referer": "https://www.douyin.com/",
            "Accept": "application/json, text/plain, */*",
        }
        cookie = _get_cookie()
        if cookie:
            headers["Cookie"] = cookie
        data = http_get_json(POST_DETAIL, params=params, headers=headers, timeout=15)
        aweme = data.get("aweme_detail") or {}
        if not aweme:
            raise ParamError("未找到该视频，可能视频不存在或已删除")
        author = aweme.get("author") or {}
        music = aweme.get("music") or {}
        return ok(data={
            "video_id": str(aweme.get("aweme_id", "")),
            "item_id": str(aweme.get("aweme_id", "")),
            "title": aweme.get("desc", ""),
            "description": aweme.get("desc", ""),
            "author_name": author.get("nickname", ""),
            "author_id": str(author.get("uid", "")),
            "author_douyin_id": author.get("sec_uid", ""),
            "publish_time": str(aweme.get("create_time", 0)),
            "video_url": video_url,
            "cover_url": (aweme.get("video") or {}).get("cover", {}).get("url_list", [""])[0],
            "duration": (aweme.get("video") or {}).get("duration", 0),
            "music_title": music.get("title", ""),
        })
    except Exception as e:
        raise UpstreamError(f"解析视频失败: {e}")


# ═══════════════════════════════════════════════════════
# 外部: video-download (文档 3.2.2)
# ═══════════════════════════════════════════════════════

@external_router.get("/video-download")
async def video_download(
    video_url: str = Query(..., description="抖音短视频URL"),
    watermark: bool = Query(False, description="是否需要水印"),
    quality: str = Query("hd", description="画质: sd/hd/original"),
):
    """获取短视频无水印下载地址 (文档 3.2.2)"""
    import re
    aweme_id = ""
    m = re.search(r'/video/(\d+)', video_url)
    if m:
        aweme_id = m.group(1)
    if not aweme_id:
        raise ParamError("无法从URL解析视频ID")
    try:
        from .endpoints import POST_DETAIL
        from .abogus import sign_params
        from .external_api import DEFAULT_UA, _get_cookie
        from .http_transport import http_get_json
        ua = DEFAULT_UA
        params = {"aweme_id": aweme_id, "aid": "6383", "device_platform": "webapp"}
        a_bogus = sign_params(params, ua)
        params["a_bogus"] = a_bogus
        headers = {"User-Agent": ua, "Referer": "https://www.douyin.com/"}
        cookie = _get_cookie()
        if cookie:
            headers["Cookie"] = cookie
        data = http_get_json(POST_DETAIL, params=params, headers=headers, timeout=15)
        aweme = data.get("aweme_detail") or {}
        if not aweme:
            raise ParamError("未找到该视频，可能视频不存在或已删除")
        video = aweme.get("video") or {}
        play_addr = video.get("play_addr", {})
        download_url = (play_addr.get("url_list") or [""])[-1] if play_addr else ""
        return ok(data={
            "video_id": str(aweme.get("aweme_id", "")),
            "item_id": str(aweme.get("aweme_id", "")),
            "download_url": download_url,
            "download_url_hd": download_url,
            "file_size": 0,
            "duration": video.get("duration", 0),
            "resolution": f"{video.get('width', 0)}x{video.get('height', 0)}",
            "format": "mp4",
            "expires_at": "",
        })
    except Exception as e:
        raise UpstreamError(f"获取下载地址失败: {e}")


# ═══════════════════════════════════════════════════════
# 兼容旧路径 (path parameters, 放在文件末尾以规避 forward ref)
# ═══════════════════════════════════════════════════════

@internal_router.get("/accounts/{account_id}/videos")
async def user_videos_legacy(account_id: str, max_cursor: int = 0, count: int = 20):
    """(兼容旧路径) 获取账号发布的视频列表"""
    return await video_list(account_id=account_id, cursor=max_cursor, page_size=count)


@internal_router.get("/accounts/{account_id}/followers")
async def user_followers_legacy(account_id: str, max_cursor: int = 0, count: int = 20):
    """(兼容旧路径) 获取粉丝列表"""
    return await follower_list(account_id=account_id, cursor=max_cursor, page_size=count)
