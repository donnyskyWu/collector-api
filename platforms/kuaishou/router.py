from __future__ import annotations
import logging
from fastapi import APIRouter, Header, Query

from app.models.common import ok
from app.core.exceptions import ApiError, ParamError, UpstreamError, NotFoundError
from .external_api import parse_from_share_url, video_download, search, get_user_works
from .internal_api import KuaishouInternalClient
from .playwright_runner import run_playwright
from .search_service import get_search_service

logger = logging.getLogger("collector.kuaishou")

internal_router = APIRouter(prefix="/api/v1/internal/kuaishou", tags=["快手-内部"])
external_router = APIRouter(prefix="/api/v1/external/kuaishou", tags=["快手-外部"])


def _format_upstream_error(prefix: str, exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return exc.message or prefix
    text = str(exc).strip()
    if not text:
        text = f"{type(exc).__name__}"
    return f"{prefix}: {text}"


def _resolve_cookie(account_id: str, platform: str = "kuaishou", label: str = "快手") -> str:
    """解析指定平台的 Cookie

    Args:
        account_id: 账号 ID
        platform: 平台名，kuaishou=创作者后台(cp), kuaishou_front=前台(www)
        label: 错误提示中的平台名
    """
    from app.core.account.registry import get_registry
    reg = get_registry()
    info = reg.get(account_id)
    if not info:
        raise NotFoundError(f"{label}账号 {account_id} 不存在")
    status = info.get("status", "active")
    if status == "relogin_needed":
        raise ParamError(f"{label}账号 Cookie 已失效，请重新登录")
    if status == "cookie_expired":
        raise ParamError(f"{label}账号 Cookie 已过期，请重新登录")
    cred = reg.get_credential(account_id)
    cookie = cred.get("cookie", "") if cred else ""
    if not cookie:
        raise ParamError(f"{label}账号 Cookie 未配置")
    # 校验平台一致性：如果 account 的 platform 与请求不符，给出清晰提示
    actual_platform = info.get("platform", "")
    if actual_platform and actual_platform != platform:
        raise ParamError(
            f"账号 {account_id} 是 {actual_platform} 平台的 Cookie，"
            f"不能用于 {label}。请导入正确的 Cookie 类型。"
        )
    return cookie


def _resolve_cp_cookie(account_id: str) -> str:
    """解析创作者后台(cp.kuaishou.com) Cookie"""
    return _resolve_cookie(account_id, platform="kuaishou", label="快手创作者后台")


# 前台 Cookie 在 search_service 中按 kuaishou_front 平台自动获取
# 外部端点如需单独传入 account_id 时使用
def _resolve_front_cookie(account_id: str) -> str:
    """解析前台(www.kuaishou.com) Cookie"""
    return _resolve_cookie(account_id, platform="kuaishou_front", label="快手前台搜索")


async def _with_kuaishou_client(cookie: str, handler):
    async def _run():
        client = KuaishouInternalClient(cookie)
        try:
            return await handler(client)
        finally:
            await client.close()
    return await run_playwright(_run)


# ═══════════ External endpoints ═══════════

@external_router.get("/parse-video",
    summary="解析快手视频分享链接",
)
async def api_parse_video(
    video_url: str = Query("", description="快手分享URL"),
    photo_id: str = Query("", description="视频photoId"),
):
    """解析快手视频 (文档 3.1.x 外部)"""
    if not video_url and not photo_id:
        raise ParamError("video_url 或 photo_id 至少提供一个")
    try:
        if video_url:
            result = await parse_from_share_url(video_url)
        else:
            raise ParamError("photo_id方式暂未支持")
        return ok(data=result)
    except ApiError:
        raise
    except Exception as e:
        raise UpstreamError(_format_upstream_error("快手解析失败", e))


@external_router.get("/video-download",
    summary="获取视频无水印下载地址",
)
async def api_video_download(
    video_url: str = Query(..., description="快手视频分享URL"),
    quality: str = Query("hd", description="画质"),
):
    """获取视频无水印下载地址"""
    try:
        result = await video_download(video_url, quality)
        return ok(data=result)
    except ApiError:
        raise
    except Exception as e:
        raise UpstreamError(_format_upstream_error("快手下载失败", e))


@external_router.get("/search-video",
    summary="搜索快手视频",
)
async def api_search_video(
    keyword: str = Query(..., description="搜索关键字"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
    account_id: str = Query("", description="可选：使用账号池中的登录态"),
):
    """关键字搜索快手视频"""
    try:
        page = cursor if cursor else "1"
        result = await get_search_service().run(keyword, page, preferred_id=account_id)
        if result.get("code") != 0:
            message = result.get("message", "快手搜索失败")
            raise UpstreamError(message)
        payload = result.get("data") or {}
        videos = payload.get("videos") or []
        payload["videos"] = videos[:max(1, min(page_size, 50))]
        payload["total"] = len(payload["videos"])
        return ok(data=payload)
    except ApiError:
        raise
    except Exception as e:
        raise UpstreamError(_format_upstream_error("快手搜索失败", e))


@external_router.get("/search-user",
    summary="搜索快手作者",
)
async def api_search_user(
    keyword: str = Query(..., description="搜索关键字"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
    account_id: str = Query("", description="可选：使用账号池中的登录态"),
):
    """搜索快手作者（用户）"""
    try:
        result = await get_search_service().run_search_user(keyword, cursor, preferred_id=account_id)
        if result.get("code") != 0:
            message = result.get("message", "快手搜索作者失败")
            raise UpstreamError(message)
        payload = result.get("data") or {}
        users = payload.get("users") or []
        payload["users"] = users[:max(1, min(page_size, 50))]
        payload["total"] = len(payload["users"])
        return ok(data=payload)
    except ApiError:
        raise
    except Exception as e:
        raise UpstreamError(_format_upstream_error("快手搜索作者失败", e))


@external_router.get("/user-videos",
    summary="获取用户作品列表",
)
async def api_user_videos(
    user_id: str = Query(..., description="快手userEid"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
    account_id: str = Query("", description="可选：使用快手前台账号池登录态"),
):
    """获取快手用户作品列表"""
    try:
        cookie = _resolve_front_cookie(account_id) if account_id else None
        result = await get_user_works(user_id, cursor, max_pages=1, cookie=cookie)
        if result.get("code") != 0:
            raise UpstreamError(result.get("message", "快手用户作品获取失败"))
        payload = result.get("data") or {}
        videos = payload.get("videos") or []
        payload["videos"] = videos[:max(1, min(page_size, 50))]
        payload["total"] = len(payload["videos"])
        return ok(data=payload)
    except ApiError:
        raise
    except Exception as e:
        raise UpstreamError(_format_upstream_error("快手用户作品获取失败", e))


# ═══════════ Cookie 导入登录 ═══════════

@internal_router.post("/login/cookie",
    summary="导入 Cookie 登录快手前台（搜索用）",
    description="从浏览器 F12 → Application → Cookies → www.kuaishou.com 完整复制 Cookie 后导入。"
                "导入后自动探活，确认搜索 API 可正常使用。")
async def login_cookie(cookie: str = Header(..., alias="X-Kuaishou-Cookie")):
    """导入快手前台（www.kuaishou.com）Cookie，用于搜索 API"""
    required = ["kuaishou.server.webday7_st", "kwssectoken", "userId"]
    missing = [k for k in required if k not in cookie]
    if missing:
        raise ParamError(
            f"Cookie 缺少必填字段: {', '.join(missing)}。"
            f"请在浏览器 F12 → Application → Cookies → www.kuaishou.com 完整复制后重试。"
        )

    reg = get_registry()
    account_id = reg.create(
        "kuaishou_front",
        {"cookie": cookie},
        nickname="快手搜索",
    )

    from .search_service import get_search_service
    probe = await get_search_service().run("测试", account_id)
    if probe.get("code") == 0:
        reg.mark_active(account_id)
        return ok(data={"account_id": account_id, "message": "Cookie 导入成功，搜索功能可用"})
    else:
        msg = probe.get("message", "探活失败")
        reg.mark_relogin_needed(account_id)
        return ok(data={
            "account_id": account_id,
            "message": f"Cookie 已入库但探活失败: {msg}。请确认 Cookie 未过期。",
        })


@internal_router.post("/login/cookie-cp",
    summary="导入 Cookie 登录快手创作者后台",
    description="从浏览器 F12 → Application → Cookies → cp.kuaishou.com 完整复制 Cookie 后导入。"
                "用于粉丝统计、作品列表等创作者后台功能。")
async def login_cookie_cp(cookie: str = Header(..., alias="X-Kuaishou-Cookie")):
    """导入创作者后台（cp.kuaishou.com）Cookie"""
    required = ["kuaishou.web.cp.api_st", "passToken", "userId"]
    missing = [k for k in required if k not in cookie]
    if missing:
        raise ParamError(
            f"Cookie 缺少必填字段: {', '.join(missing)}。"
            f"请在浏览器 F12 → Application → Cookies → cp.kuaishou.com 完整复制后重试。"
        )

    reg = get_registry()
    account_id = reg.create(
        "kuaishou",
        {"cookie": cookie},
        nickname="快手创作者",
    )

    # 探活：验证创作者后台可访问
    try:
        from .internal_api import KuaishouInternalClient
        client = KuaishouInternalClient(cookie)
        try:
            result = await client.get_video_list("", 1)
            if isinstance(result, dict) and "videos" in result:
                reg.mark_active(account_id)
                return ok(data={"account_id": account_id, "message": "创作者后台 Cookie 导入成功"})
        finally:
            await client.close()
    except Exception as e:
        reg.mark_relogin_needed(account_id)
        return ok(data={
            "account_id": account_id,
            "message": f"Cookie 已入库但探活失败: {e}。请确认 Cookie 未过期。",
        })


# ═══════════ Internal endpoints ═══════════

@internal_router.get("/follower-stats",
    summary="快手粉丝统计",
)
async def api_follower_stats(account_id: str = Query(..., description="账号ID")):
    """快手粉丝统计"""
    try:
        cookie = _resolve_cp_cookie(account_id)
        result = await _with_kuaishou_client(cookie, lambda c: c.get_follower_stats())
        return ok(data=result)
    except ApiError:
        raise
    except Exception as e:
        logger.exception("快手粉丝统计失败 account_id=%s", account_id)
        raise UpstreamError(_format_upstream_error("快手粉丝统计失败", e))


@internal_router.get("/follower-list",
    summary="快手粉丝列表",
)
async def api_follower_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """快手粉丝列表"""
    try:
        cookie = _resolve_cp_cookie(account_id)
        result = await _with_kuaishou_client(cookie, lambda c: c.get_follower_list(cursor, page_size))
        return ok(data=result)
    except ApiError:
        raise
    except Exception as e:
        logger.exception("快手粉丝列表失败 account_id=%s", account_id)
        raise UpstreamError(_format_upstream_error("快手粉丝列表失败", e))


@internal_router.get("/video-list",
    summary="快手创作者后台作品列表",
)
async def api_video_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """快手作品列表"""
    try:
        cookie = _resolve_cp_cookie(account_id)
        result = await _with_kuaishou_client(cookie, lambda c: c.get_video_list(cursor, page_size))
        return ok(data=result)
    except ApiError:
        raise
    except Exception as e:
        logger.exception("快手作品列表失败 account_id=%s", account_id)
        raise UpstreamError(_format_upstream_error("快手作品列表失败", e))


@internal_router.get("/video-stats",
    summary="快手作品详细数据",
)
async def api_video_stats(
    account_id: str = Query(..., description="账号ID"),
    video_url: str = Query("", description="作品URL"),
    photo_id: str = Query("", description="作品photoId"),
):
    """快手作品详细数据"""
    try:
        cookie = _resolve_cp_cookie(account_id)
        result = await _with_kuaishou_client(
            cookie, lambda c: c.get_video_stats(video_url, photo_id))
        return ok(data=result)
    except ApiError:
        raise
    except Exception as e:
        logger.exception("快手作品详情失败 account_id=%s photo_id=%s", account_id, photo_id)
        raise UpstreamError(_format_upstream_error("快手作品详情失败", e))
