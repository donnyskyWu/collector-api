"""B站数据采集 API 路由 — 内部平台，保持原有 B站 API 风格"""
from __future__ import annotations

import time as time_module
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Query

from app.core.account.registry import get_registry
from app.core.exceptions import AuthError, UpstreamError

from .client import BilibiliClient
from .models import (
    AudioStream, BilibiliVideoResponse,
    LoginPollResponse, LoginQRCodeResponse,
    PlayUrlResponse, PlayUrlsBatchResponse,
    PopularListResponse, RelatedVideosResponse,
    SearchResponse, SearchUserItem, SearchUserResponse,
    SeriesItem, SeriesListResponse, StreamInfo,
    SubtitleContent, SubtitleInfo, SubtitleResponse,
    TagItem, UserInfoResponse, UserVideoItem, UserVideosResponse,
    VideoDetailResponse, VideoPage, VideoStat,
)
from .session import (
    create_auth_key, get_cookie_by_auth_key,
    get_cookie_string, save_cookie,
)

router = APIRouter(prefix="/api/v1/internal/bilibili", tags=["B站"])

# ─── 内部工具 ────────────────────────────────────────────────

def _now_ms() -> int:
    return int(time_module.time() * 1000)


def _ok(data=None, request_id="", message="success"):
    return {"code": 0, "message": message, "data": data,
            "request_id": request_id, "timestamp": _now_ms()}


def _resolve_cookie(auth_key: str | None = None,
                    cookie_header: str | None = None,
                    account_id: str | None = None) -> str | None:
    """按优先级解析 Cookie：account_id(registry) > auth_key > header > 本地存储"""
    if account_id:
        registry = get_registry()
        cred = registry.get_credential(account_id)
        if cred:
            cookie = cred.get("cookie", "")
            if cookie:
                return cookie
    if auth_key:
        cookie = get_cookie_by_auth_key(auth_key)
        if cookie:
            return cookie
    if cookie_header:
        return cookie_header
    return get_cookie_string() or None


def _make_client(cookie: str | None = None,
                 auth_key: str | None = None,
                 account_id: str | None = None) -> BilibiliClient:
    resolved = _resolve_cookie(auth_key, cookie, account_id)
    return BilibiliClient(cookie=resolved)


def _video_summary(item: dict) -> BilibiliVideoResponse:
    # 兼容 popular/related（含 owner/stat）和 search（扁平字段）两种格式
    owner = item.get("owner") or {}
    if not owner and "mid" in item:
        owner = {"mid": item.get("mid", 0), "name": item.get("author", ""), "face": item.get("upic", "")}
    stat = item.get("stat") or {}
    if not stat and "play" in item:
        stat = {"aid": item.get("aid", 0), "view": item.get("play", 0),
                "like": item.get("like", 0), "danmaku": item.get("danmaku", 0),
                "reply": item.get("review", 0), "favorite": item.get("favorites", 0),
                "coin": item.get("coins", 0), "share": item.get("share", 0)}
    # duration 可能是 "20:7" 这种字符串格式
    dur = item.get("duration", 0)
    if isinstance(dur, str) and ":" in dur:
        parts = dur.split(":")
        dur = sum(int(p) * (60 ** i) for i, p in enumerate(reversed(parts)))
    return BilibiliVideoResponse(
        bvid=item.get("bvid", ""),
        aid=item.get("aid", 0),
        title=item.get("title", ""),
        pic=item.get("pic", ""),
        duration=dur,
        pubdate=item.get("pubdate", 0),
        desc=item.get("desc", item.get("description", "")),
        owner=owner,
        stat=stat,
        tname=item.get("tname", item.get("typename", "")),
    )


def _parse_stat(stat_dict: dict) -> VideoStat:
    return VideoStat(
        aid=stat_dict.get("aid", 0),
        view=stat_dict.get("view", stat_dict.get("play", 0)),
        danmaku=stat_dict.get("danmaku", stat_dict.get("video_review", 0)),
        reply=stat_dict.get("reply", 0),
        favorite=stat_dict.get("favorite", stat_dict.get("favorites", 0)),
        coin=stat_dict.get("coin", 0),
        share=stat_dict.get("share", 0),
        like=stat_dict.get("like", 0),
        now_rank=stat_dict.get("now_rank", 0),
        his_rank=stat_dict.get("his_rank", 0),
    )

# ═══════════════════════════════════════════════════════════════
# 1. 扫码登录
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/login/qrcode",
    summary="生成登录二维码",
)
async def generate_qrcode():
    """生成 B 站扫码登录二维码。
    返回 qrcode_key 和扫码 URL，前端可用 qrcode_image 显示二维码图片。
    """
    try:
        client = _make_client()
        data = await client.login_generate_qrcode()
        qrcode_key = data.get("qrcode_key", "")
        qrcode_url = data.get("url", "")
        # 使用 qrserver 生成二维码图片
        qr_image = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={quote(qrcode_url)}"
        return _ok(data=LoginQRCodeResponse(
            qrcode_key=qrcode_key,
            qrcode_url=qrcode_url,
            qrcode_image=qr_image,
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"生成二维码失败: {e}")


@router.get(
    "/login/poll",
    summary="轮询扫码状态",
)
async def poll_login(
    qrcode_key: str = Query(..., description="从生成二维码接口获取的 key"),
):
    """轮询扫码登录状态。

    前端应每 2-3 秒调用一次此接口：
    - pending → 等待扫码
    - scanned → 已扫码，等待确认
    - confirmed → **登录成功**，返回 auth_key
    - expired → 二维码已过期，需重新生成
    """
    try:
        client = _make_client()
        status, cookie_str, user_info, message = await client.login_poll(qrcode_key)

        if status == "confirmed" and cookie_str:
            # 保存 Cookie 并生成 auth_key
            save_cookie(cookie_str, user_info)
            auth_key = create_auth_key(cookie_str, user_info)
            return _ok(data=LoginPollResponse(
                status="confirmed",
                message="登录成功",
                auth_key=auth_key,
                user_info=user_info,
            ).model_dump())

        return _ok(data=LoginPollResponse(status=status, message=message or "").model_dump())
    except Exception as e:
        raise UpstreamError(f"轮询扫码状态失败: {e}")


@router.get(
    "/user/me",
    summary="获取当前登录用户信息",
)
async def get_my_info(
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    """获取当前扫码登录用户的 mid、昵称、头像等"""
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        info = await client.get_self_info()
        if info:
            return _ok(data=UserInfoResponse(**info).model_dump())
        return _ok(data={"logged_in": False, "message": "未登录，请先扫码"})
    except Exception as e:
        raise UpstreamError(f"获取用户信息失败: {e}")


@router.get(
    "/user/{mid}/info",
    summary="获取指定用户的公开信息",
)
async def get_user_info(
    mid: int,
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        data = await client.get_user_info(mid)
        return _ok(data=UserInfoResponse(
            mid=data.get("mid", mid),
            name=data.get("name", ""),
            face=data.get("face", ""),
            level=data.get("level", 0),
            sign=data.get("sign", ""),
            following=data.get("following", 0),
            follower=data.get("follower", 0),
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取用户信息失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 3. 用户发布列表（核心功能）
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/user/me/videos",
    summary="获取自己发布的作品列表（需登录）",
)
async def get_my_videos(
    pn: int = Query(1, ge=1, description="页码"),
    ps: int = Query(30, ge=1, le=50, description="每页数量"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    """获取当前登录账号的投稿列表。
    需要先扫码登录获取 auth_key 或 Cookie。
    """
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        info = await client.get_self_info()
        if not info:
            raise AuthError("未登录，请先扫码登录")
        mid = info.get("mid", 0)
        raw = await client.get_user_videos(mid, pn, ps)
        vlist = raw.get("list", {}).get("vlist", []) if isinstance(raw, dict) else []
        page_data = raw.get("page", {}) if isinstance(raw, dict) else {}
        items = [
            UserVideoItem(
                bvid=v.get("bvid", ""), aid=v.get("aid", 0),
                title=v.get("title", ""), pic=v.get("pic", ""),
                description=v.get("description", ""),
                duration=v.get("length", v.get("duration", 0)),
                pubdate=v.get("created", 0),
                created=v.get("created", 0),
                play=v.get("play", 0),
                video_review=v.get("video_review", 0),
                favorites=v.get("favorites", 0),
                mid=v.get("mid", mid),
                author=v.get("author", info.get("name", "")),
                tname=v.get("tname", ""),
            ) for v in vlist
        ]
        return _ok(data=UserVideosResponse(
            mid=mid, name=info.get("name", ""), face=info.get("face", ""),
            total=page_data.get("count", 0), pn=pn, ps=ps, items=items,
        ).model_dump())
    except HTTPException:
        raise
    except Exception as e:
        raise UpstreamError(f"获取视频列表失败: {e}")

# ═══════════════════════════════════════════════════════════════

@router.get(
    "/user/{mid}/videos",
    summary="获取用户的投稿/发布视频列表",
)
async def get_user_videos(
    mid: int,
    pn: int = Query(1, ge=1, description="页码"),
    ps: int = Query(30, ge=1, le=50, description="每页数量"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    """获取指定 UP 主发布的视频列表，包含封面、标题、播放量等数据"""
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        raw = await client.get_user_videos(mid, pn, ps)

        vlist = raw.get("list", {}).get("vlist", []) if isinstance(raw, dict) else []
        page_data = raw.get("page", {}) if isinstance(raw, dict) else {}
        items = [
            UserVideoItem(
                bvid=v.get("bvid", ""), aid=v.get("aid", 0),
                title=v.get("title", ""), pic=v.get("pic", ""),
                description=v.get("description", ""),
                duration=v.get("length", v.get("duration", 0)),
                pubdate=v.get("created", 0),
                created=v.get("created", 0),
                play=v.get("play", 0),
                video_review=v.get("video_review", 0),
                favorites=v.get("favorites", 0),
                mid=v.get("mid", mid),
                author=v.get("author", ""),
                tname=v.get("tname", ""),
            ) for v in vlist
        ]

        return _ok(data=UserVideosResponse(
            mid=mid,
            name=page_data.get("name", ""),
            face=page_data.get("face", ""),
            total=page_data.get("count", 0),
            pn=pn,
            ps=ps,
            items=items,
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取用户视频列表失败: {e}")

# 4. 作品详情（含各分P下载地址）
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/popular",
    summary="热门视频列表",
)
async def get_popular(
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        items = await client.get_popular()
        return _ok(data=PopularListResponse(
            items=[_video_summary(v) for v in items], total=len(items),
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取热门视频失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 6. 视频详情
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/video/{bvid}",
    summary="视频详情（含三连数据、分P、字幕列表）",
)
async def get_video_detail(
    bvid: str,
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        raw = await client.get_video_detail(bvid=bvid)
        stat = _parse_stat(raw.get("stat", {}))
        pages = [
            VideoPage(cid=p.get("cid", 0), page=p.get("page", 1),
                      part=p.get("part", ""), duration=p.get("duration", 0))
            for p in raw.get("pages", [])
        ]
        subs = raw.get("subtitle", {}).get("subtitles", [])
        subtitles = [SubtitleInfo(**s) for s in subs]
        # 合并 tags 和评论数
        try:
            tags_raw = await client.get_video_tags(bvid)
            tags = [TagItem(**t) for t in tags_raw]
        except Exception:
            tags = []
        try:
            aid = raw.get("aid", 0)
            rc = await client.get_reply_count(aid)
            reply_count = rc.get("count", 0) if isinstance(rc, dict) else int(rc)
        except Exception:
            reply_count = 0
        return _ok(data=VideoDetailResponse(
            bvid=raw["bvid"], aid=raw["aid"],
            title=raw.get("title", ""), pic=raw.get("pic", ""),
            description=raw.get("desc", ""),
            tname=raw.get("tname", ""),
            duration=raw.get("duration", 0),
            pubdate=raw.get("pubdate", 0), ctime=raw.get("ctime", 0),
            stat=stat, owner=raw.get("owner", {}),
            videos=raw.get("videos", 1), pages=pages, subtitles=subtitles,
            tags=tags, reply_count=reply_count,
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取视频详情失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 7. 搜索
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/search/user",
    summary="搜索用户（按昵称查找UP主）",
)
async def search_user(
    keyword: str = Query(..., description="UP主昵称关键词"),
    page: int = Query(1, ge=1, description="页码"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    """按昵称搜索 UP 主，返回 mid（用户ID），用于后续调用 user/{mid}/videos 获取作品列表。"""
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        raw = await client.search_user(keyword, page)
        result_list: list[dict] = raw.get("result", [])
        items = [
            SearchUserItem(
                mid=u.get("mid", 0), uname=u.get("uname", ""),
                upic=u.get("upic", ""), usign=u.get("usign", ""),
                fans=u.get("fans", 0), videos=u.get("videos", 0),
                level=u.get("level", 0),
            ) for u in result_list
        ]
        return _ok(data=SearchUserResponse(
            keyword=keyword, items=items,
            total=raw.get("numResults", len(items)),
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"搜索用户失败: {e}")


@router.get(
    "/search",
    summary="搜索视频",
)
async def search_videos(
    keyword: str = Query(..., description="搜索关键词"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=50, description="每页数量"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        raw = await client.search_videos(keyword, page, page_size)
        result_list: list[dict] = raw.get("result", [])
        return _ok(data=SearchResponse(
            keyword=keyword, page=page, pagesize=page_size,
            num_results=raw.get("numResults", 0),
            num_pages=raw.get("numPages", 0),
            items=[_video_summary(v) for v in result_list],
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"搜索视频失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 8. 相关推荐
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/video/{bvid}/related",
    summary="相关视频推荐",
)
async def get_related_videos(
    bvid: str,
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        items = await client.get_related_videos(bvid)
        return _ok(data=RelatedVideosResponse(items=[_video_summary(v) for v in items]).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取相关视频失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 9. 热门系列
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/popular/series",
    summary="热门系列列表（周榜）",
)
async def get_popular_series(
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        items = await client.get_popular_series_list()
        return _ok(data=SeriesListResponse(items=[SeriesItem(**s) for s in items]).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取热门系列失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 10. 视频下载地址
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/video/{bvid}/playurl",
    summary="视频下载地址",
)
async def get_playurl(
    bvid: str,
    cid: int | None = Query(None, description="分P cid，不传自动获取第一个"),
    qn: int = Query(80, description="清晰度: 16流畅 32清晰 64高清 80超清 1204K"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        if cid is None:
            detail = await client.get_video_detail(bvid=bvid)
            cid = detail.get("cid", 0)
            if not cid:
                raise ValueError("无法获取 cid")
        raw = await client.get_playurl(bvid, cid, qn)
        dash = raw.get("dash", {})
        vs = [
            StreamInfo(
                quality=v.get("id", 0),
                quality_desc=f"{v.get('width',0)}x{v.get('height',0)}",
                base_url=v.get("base_url", v.get("baseUrl", "")),
                backup_urls=v.get("backup_url", v.get("backupUrl", [])),
                width=v.get("width", 0), height=v.get("height", 0),
                codecs=v.get("codecs", ""),
            ) for v in dash.get("video", [])
        ]
        audios = [
            AudioStream(
                id=a.get("id", 0),
                base_url=a.get("base_url", a.get("baseUrl", "")),
                bandwidth=a.get("bandwidth", 0),
                codecs=a.get("codecs", ""),
            ) for a in dash.get("audio", [])
        ]
        if not vs:
            for d in raw.get("durl", []):
                vs.append(StreamInfo(
                    quality=raw.get("quality", 0),
                    quality_desc=(raw.get("accept_description") or [""])[0],
                    base_url=d.get("url", ""),
                    backup_urls=d.get("backup_url", []),
                ))
        return _ok(data=PlayUrlResponse(
            bvid=bvid, aid=raw.get("aid", 0), cid=cid,
            quality=raw.get("quality", 0),
            quality_desc=(raw.get("accept_description") or [""])[0],
            video_streams=vs, audio_streams=audios,
            duration=raw.get("timelength", 0) // 1000,
        ).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取播放地址失败: {e}")

# ═══════════════════════════════════════════════════════════════
# 11. 批量下载（所有分P）
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/video/{bvid}/playurls",
    summary="批量下载地址（所有分P）",
)
async def get_all_playurls(
    bvid: str,
    qn: int = Query(80, description="清晰度: 16流畅 32清晰 64高清 80超清"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    """获取视频所有分P的下载地址，一次返回全部。"""
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        detail = await client.get_video_detail(bvid=bvid)
        aid = detail.get("aid", 0)
        pages = detail.get("pages", [])
        if not pages:
            raise ValueError("该视频没有分P数据")
        items = []
        for p in pages:
            cid = p.get("cid", 0)
            raw = await client.get_playurl(bvid, cid, qn)
            dash = raw.get("dash", {})
            vs = [StreamInfo(
                quality=v.get("id", 0),
                quality_desc=f"{v.get('width',0)}x{v.get('height',0)}",
                base_url=v.get("base_url", v.get("baseUrl", "")),
                backup_urls=v.get("backup_url", []),
                width=v.get("width", 0), height=v.get("height", 0),
                codecs=v.get("codecs", ""),
            ) for v in dash.get("video", [])]
            audios = [AudioStream(
                id=a.get("id", 0),
                base_url=a.get("base_url", a.get("baseUrl", "")),
                bandwidth=a.get("bandwidth", 0),
                codecs=a.get("codecs", ""),
            ) for a in dash.get("audio", [])]
            if not vs:
                for d in raw.get("durl", []):
                    vs.append(StreamInfo(
                        quality=raw.get("quality", 0),
                        quality_desc=(raw.get("accept_description") or [""])[0],
                        base_url=d.get("url", ""),
                        backup_urls=d.get("backup_url", []),
                    ))
            items.append(PlayUrlResponse(
                bvid=bvid, aid=aid, cid=cid,
                quality=raw.get("quality", 0),
                quality_desc=(raw.get("accept_description") or [""])[0],
                video_streams=vs, audio_streams=audios,
                duration=raw.get("timelength", 0) // 1000,
            ))
        return _ok(data=PlayUrlsBatchResponse(bvid=bvid, aid=aid, total=len(items), pages=items).model_dump())
    except Exception as e:
        raise UpstreamError(f"获取批量下载地址失败: {e}")


# ═══════════════════════════════════════════════════════════════
# 12. 字幕
# ═══════════════════════════════════════════════════════════════

@router.get(
    "/video/{bvid}/subtitles",
    summary="字幕内容",
)
async def get_subtitles(
    bvid: str,
    cid: int | None = Query(None, description="分P cid"),
    cookie: str | None = Header(None, alias="x-bilibili-cookie"),
    auth_key: str | None = Header(None, alias="X-Auth-Key"),
    account_id: str | None = Header(None, alias="X-Account-Id"),
):
    try:
        client = _make_client(cookie=cookie, auth_key=auth_key, account_id=account_id)
        if cid is None:
            detail = await client.get_video_detail(bvid=bvid)
            cid = detail.get("cid", 0)
            if not cid:
                raise ValueError("无法获取 cid")
        player = await client.get_player_info(bvid, cid)
        subs_raw = player.get("subtitle", {}).get("subtitles", [])
        results = []
        for s in subs_raw:
            lines_raw = await client.fetch_subtitle_json(s.get("subtitle_url", ""))
            results.append(SubtitleResponse(
                bvid=bvid, cid=cid,
                lan=s.get("lan", ""), lan_doc=s.get("lan_doc", ""),
                lines=[
                    SubtitleContent(from_time=l.get("from", 0),
                                    to_time=l.get("to", 0),
                                    content=l.get("content", ""),
                                    sid=l.get("sid", 0))
                    for l in lines_raw
                ],
            ))
        return _ok(data=[r.model_dump() for r in results])
    except Exception as e:
        raise UpstreamError(f"获取字幕失败: {e}")
