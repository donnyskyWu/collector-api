"""微信公众号 API — 对齐文档 2.1 + 保留增强"""

from __future__ import annotations
import logging
import time as time_module
import uuid
import json
from fastapi import APIRouter, HTTPException, Query, Header

from app.core.exceptions import RestrictedError, UpstreamError, AuthError, NotFoundError
from app.models.common import ok
from app.core.account.registry import get_registry

logger = logging.getLogger("collector.wechat_mp")
internal_router = APIRouter(prefix="/api/v1/internal/wechat-mp", tags=["微信公众号"])



def _get_session(account_id: str) -> dict:
    """从注册表获取公众号 session"""
    reg = get_registry()
    cred = reg.get_credential(account_id) if account_id else None
    if not cred or not cred.get("token") or not cred.get("cookie"):
        raise AuthError("未登录, 请先通过 Cookie 导入登录")
    return {"token": cred["token"], "cookie": cred["cookie"]}


def _get_any_session() -> dict:
    """从注册表找到第一个可用公众号 session"""
    reg = get_registry()
    for acct in reg.list_by_platform("wechat_mp"):
        cred = reg.get_credential(acct["account_id"])
        if cred and cred.get("token") and cred.get("cookie"):
            return {"token": cred["token"], "cookie": cred["cookie"]}
    raise AuthError("未找到任何公众号会话，请先通过 /login/cookie 导入")


# ═══════════ 搜索 (保留增强) ═══════════

@internal_router.get("/search-account")
async def search_account(
    keyword: str = Query(..., description="公众号名称关键词"),
    count: int = Query(5, description="返回数量"),
    account_id: str = Query("", description="会话账号ID（可选，不传则用默认session）"),
):
    """搜索公众号 (增强) — 返回 fakeid，用于 article-list"""
    try:
        session = _get_session(account_id) if account_id else _get_any_session()
        from .client import search_account as _search
        result = _search(keyword, session, count=count)
        return ok(data=result)
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 文档 2.1.3 文章列表 ═══════════

@internal_router.get("/article-list")
async def article_list(
    account_id: str = Query(..., description="会话账号ID"),
    fakeid: str = Query(..., description="公众号fakeid（通过搜索接口获取）"),
    offset: int = Query(0, description="分页偏移量"),
    count: int = Query(20, description="每页数量"),
    begin_date: str = Query("", description="起始日期"),
    end_date: str = Query("", description="结束日期"),
):
    """获取公众号已发布的文章列表 (文档 2.1.3)"""
    try:
        session = _get_session(account_id)
        from .client import get_articles_list as _articles
        result = _articles(fakeid, session, begin=offset, count=min(count, 20))
        return ok(data={
            "total": result.get("total", 0),
            "articles": result.get("list", []),
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 自己公众号的发表记录 ═══════════

@internal_router.get("/publish-list")
async def publish_list(
    account_id: str = Query(..., description="会话账号ID"),
    begin: int = Query(0, description="起始位置"),
    end: int = Query(5, description="结束位置"),
    publish_type: str = Query("101_1", description="发表类型"),
):
    """获取自己公众号的发表记录列表"""
    try:
        session = _get_session(account_id)
        from .client import get_publish_list as _publish
        result = _publish(session, begin=begin, end=end, publish_type=publish_type)
        return ok(data=result)
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 文章详情采集 (增强) ═══════════

@internal_router.get("/article-download")
async def article_download(
    account_id: str = Query(..., description="会话账号ID"),
    url: str = Query(..., description="文章URL"),
):
    """下载单篇文章内容 (增强)

    使用 asyncio.to_thread 执行同步下载函数（含 Playwright 浏览器渲染），
    避免 Playwright sync API 与 FastAPI asyncio 事件循环冲突。
    """
    import asyncio
    # P0-7: SSRF 校验
    try:
        from app.core.ssrf import validate_share_url
        url = validate_share_url(url, "wechat_mp")
    except Exception as e:
        from app.core.exceptions import ParamError
        raise ParamError(f"URL 校验失败: {e}")

    try:
        session = _get_session(account_id)
        from .client import download_article as _download
        result = await asyncio.to_thread(_download, url, session)
        return ok(data=result)
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 批量采集 (增强) ═══════════

@internal_router.post("/article-collect")
async def article_collect(
    account_name: str = Query(..., description="公众号名称"),
    account_id: str = Query(..., description="会话账号ID"),
    limit: int = Query(10, ge=1, le=100, description="采集数量上限"),
):
    """批量采集公众号历史文章 (增强), 自动存入 DB"""
    import asyncio
    try:
        session = _get_session(account_id)
        from .scraper import discover_articles_by_account, collect_single_article
        from .db import get_article_urls, save_article
        known_urls = get_article_urls(account_name)
        loop = asyncio.get_running_loop()
        preview = await loop.run_in_executor(
            None, discover_articles_by_account, account_name, session, limit, known_urls
        )
        results = list(preview.get("results") or [])
        articles = []
        for item in results[:limit]:
            url = item.get("url", "")
            if not url:
                continue
            try:
                r = await asyncio.to_thread(collect_single_article, url, session=session)
                if r.get("ok"):
                    article = r.get("article", {})
                    article["account_name"] = account_name
                    save_article(article, account_name=account_name)
                    articles.append(article)
            except Exception:
                pass
        return ok(data={
            "task_id": uuid.uuid4().hex[:12],
            "account_name": account_name,
            "status": "completed",
            "stop_reason": preview.get("stop_reason", "exhausted"),
            "total": len(results),
            "collected": len(articles),
            "articles": articles[:5],
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 自己文章互动数据 (图文分析) ═══════════

@internal_router.get("/article-data",
                     summary="自己文章互动数据 (阅读/在看/点赞/评论/分享)",
                     description="解析图文分析页 /misc/appmsganalysis，返回自己已群发文章的真实互动数据。"
                                 "仅对自己账号有效。传 msgid (appmsgid_itemidx) 或 appmsgid+idx，附 publish_date。")
async def article_data(
    account_id: str = Query(..., description="会话账号ID（须为自己账号）"),
    publish_date: str = Query(..., description="发表日期 YYYY-MM-DD（见 publish-list 的 publish_time）"),
    msgid: str = Query("", description="msgid，格式 appmsgid_itemidx；不传则用 appmsgid+idx 拼接"),
    appmsgid: str = Query("", description="文章 appmsgid（msgid 未传时必填）"),
    idx: int = Query(1, description="文章在群发中的位置 itemidx（默认 1）"),
):
    import asyncio
    mid = msgid.strip() or (f"{appmsgid.strip()}_{idx}" if appmsgid.strip() else "")
    if not mid:
        from app.core.exceptions import ParamError
        raise ParamError("需提供 msgid 或 appmsgid。")
    try:
        session = _get_session(account_id)
        from .analysis import get_article_analysis
        result = await asyncio.to_thread(get_article_analysis, session, mid, publish_date.strip())
        return ok(data=result)
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/articles-with-data",
                     summary="一键拉取全部文章+互动数据 (限速)",
                     description="先取发表记录，再逐篇解析图文分析页拿互动数据。"
                                 "微信有频控，逐篇间隔 delay 秒，建议 limit 不要过大。仅对自己账号有效。")
async def articles_with_data(
    account_id: str = Query(..., description="会话账号ID（须为自己账号）"),
    begin: int = Query(0, description="发表记录起始位置"),
    end: int = Query(20, description="发表记录结束位置"),
    limit: int = Query(20, ge=1, le=100, description="最多采集多少篇（含互动数据）"),
    delay: float = Query(3.0, ge=1.0, le=10.0, description="逐篇请求间隔秒数（防频控）"),
    publish_type: str = Query("101_1", description="发表类型"),
):
    import asyncio
    try:
        session = _get_session(account_id)
        from .analysis import get_articles_with_stats
        result = await asyncio.to_thread(
            get_articles_with_stats, session,
            begin=begin, end=end, publish_type=publish_type, limit=limit, delay=delay,
        )
        return ok(data=result)
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 登录状态检查 (保留) ═══════════

@internal_router.get("/login/status")
async def login_status(account_id: str = Query(..., description="会话账号ID")):
    """通过微信后台真实请求检查登录状态。"""
    import asyncio

    registry = get_registry()
    try:
        session = _get_session(account_id)
    except Exception as exc:
        logger.warning("公众号账号 %s 缺少可用登录凭据：%s", account_id, exc)
        registry.mark_expired(account_id)
        return ok(data={"logged_in": False, "message": "登录态已失效，请重新扫码"})

    from .scraper import validate_session
    try:
        probe = await asyncio.wait_for(
            asyncio.to_thread(
                validate_session,
                session["cookie"],
                session["token"],
                10,
                False,
            ),
            timeout=15,
        )
    except Exception as exc:
        logger.warning("公众号账号 %s 真实探活失败：%s", account_id, exc)
        return ok(data={"logged_in": None, "message": "暂时无法确认登录状态"})

    if probe.get("valid") is True:
        registry.touch(account_id)
        return ok(data={"logged_in": True, "message": "登录态有效"})
    if probe.get("expired") is not True:
        return ok(data={
            "logged_in": None,
            "message": probe.get("message", "暂时无法确认登录状态"),
        })
    registry.mark_expired(account_id)
    return ok(data={"logged_in": False, "message": "登录态已失效，请重新扫码"})


# ═══════════ 采集任务状态查询 (保留) ═══════════

@internal_router.get("/tasks/{task_id}")
async def task_status(task_id: str):
    """查询采集任务状态"""
    # Tasks are in-memory for now (simplified from original SQLite task table)
    return ok(data={"task_id": task_id, "status": "completed", "note": "任务状态查询—简化实现"})


# ═══════════ 已采集文章列表 (保留) ═══════════

@internal_router.get("/articles")
async def article_db_list(
    account_name: str = Query("", description="按公众号筛选"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
):
    """获取已采集的文章列表"""
    from .db import query_articles
    rows = query_articles(account_name, page, page_size)
    items = [{
        "id": r["id"],
        "title": r["title"],
        "url": r["url"],
        "publish_time": r["publish_time"],
    } for r in rows]
    return ok(data={"total": len(items), "items": items})


# ═══════════ 单篇文章详情 (保留) ═══════════

@internal_router.get("/articles/{article_id}")
async def article_db_detail(article_id: int):
    """获取已采集的单篇文章详情"""
    from .db import get_article_by_id
    import json
    row = get_article_by_id(article_id)
    if not row:
        raise NotFoundError("文章不存在")
    content_blocks = json.loads(row.get("content_blocks", "[]") or "[]")
    image_urls = json.loads(row.get("image_urls", "[]") or "[]")
    return ok(data={
        "title": row["title"],
        "url": row["url"],
        "account_name": row.get("account_name", ""),
        "author": row.get("author", ""),
        "publish_time": row.get("publish_time", ""),
        "summary": row.get("summary", ""),
        "content_text": row.get("content_text", ""),
        "content_blocks": content_blocks,
        "image_urls": image_urls,
    })


# ═══════════ 已采集公众号列表 (保留) ═══════════

@internal_router.get("/accounts")
async def accounts_db_list():
    """获取已采集的公众号列表"""
    from .db import _articles_db
    rows = _articles_db.fetchall(
        "SELECT DISTINCT account_name, COUNT(*) as article_count FROM articles GROUP BY account_name ORDER BY account_name"
    )
    return ok(data=[{"name": r["account_name"], "article_count": r["article_count"]} for r in rows])


# ═══════════ 扫码登录 (保留) ═══════════

@internal_router.post("/login/qrcode")
async def login_qrcode():
    """扫码登录微信公众平台"""
    import asyncio
    try:
        from .scraper import ensure_session
        session, action = await asyncio.to_thread(ensure_session, timeout_seconds=120)
        if action == "logged_in":
            reg = get_registry()
            account_id = reg.create("wechat_mp", {"token": session.get("token", ""), "cookie": session.get("cookie", "")}, nickname="公众号")
            return ok(data={"account_id": account_id, "message": "扫码登录成功"})
        return ok(data={"account_id": "", "message": "检测到有效登录态"})
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 导入 Cookie 登录 ═══════════

@internal_router.post("/login/cookie")
async def login_cookie(
    token: str = Header(..., alias="X-WeChat-Token"),
    cookie: str = Header(..., alias="X-WeChat-Cookie"),
):
    """导入 cookie+token 登录公众号"""
    reg = get_registry()
    account_id = reg.create("wechat_mp", {"token": token, "cookie": cookie}, nickname="公众号会话")
    return ok(data={"account_id": account_id, "message": "登录成功"})


# ═══════════ 受限端点 (文档 2.1.1 / 2.1.2 / 2.1.4) ═══════════

@internal_router.get("/follower-stats")
async def follower_stats(account_id: str = Query(..., description="会话账号ID（须为自己账号）")):
    """公众号粉丝统计 — 从自己账号的「用户管理」页解析总数与分组。

    仅对自己的账号有效（用自己登录态访问自己的用户管理页）。
    日增/日减/净增等趋势数据 web 后台不内联返回，仍标记为受限。
    """
    import asyncio
    try:
        session = _get_session(account_id)
        from .followers import get_follower_data
        data = await asyncio.to_thread(get_follower_data, session)
        return ok(data={
            "total_followers": data.get("total_followers"),
            "groups": data.get("groups", []),
            "new_followers_today": None,
            "unfollowed_today": None,
            "net_growth_today": None,
            "stat_date": "",
            "_restricted": ["new_followers_today", "unfollowed_today", "net_growth_today"],
            "_restricted_note": "粉丝总数/分组可从用户管理页获取；日增减趋势 web 后台不内联返回，需数据分析接口。",
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/follower-list")
async def follower_list(account_id: str = Query(..., description="会话账号ID（须为自己账号）")):
    """公众号粉丝列表 — 解析自己账号「用户管理」页的 wx.cgiData。

    返回 openid / 昵称 / 备注 / 关注时间 / 头像 / unionid。
    限制：微信网页后台仅内联首批（约20条）+ 总数，全量需前端增量加载。
    """
    import asyncio
    try:
        session = _get_session(account_id)
        from .followers import get_follower_data
        data = await asyncio.to_thread(get_follower_data, session)
        return ok(data={
            "total": data.get("total_followers", 0),
            "returned": data.get("returned", 0),
            "followers": data.get("followers", []),
            "groups": data.get("groups", []),
            "_note": data.get("_note", ""),
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/article-stats")
async def article_stats(
    account_id: str = Query(..., description="会话账号ID"),
    article_url: str = Query(..., description="文章URL"),
):
    """公众号文章数据 — 正文可获取，阅读量/互动数据需后台"""
    import asyncio
    try:
        session = _get_session(account_id)
        from .client import download_article as _download
        result = await asyncio.to_thread(_download, article_url, session)
        return ok(data={
            "article_id": "",
            "title": result.get("title", ""),
            "read_count": None,
            "like_count": None,
            "share_count": None,
            "comment_count": None,
            "favorite_count": None,
            "stat_date": "",
            "content_text": result.get("content_text", ""),
            "_restricted": ["read_count", "like_count", "share_count", "comment_count", "favorite_count"],
            "_restricted_note": "阅读/点赞/在看等互动数据需调用 mp/getappmsgext，依赖手机微信端 appmsg_token+cookie（需抓包获取），PC 网页后台登录态无法获取；本接口仅能拿到正文。",
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 官方 API（AppID + AppSecret）═══════════
# 适用于已认证的公众号/服务号，通过 access_token 调用微信官方接口

def _get_official_credential(account_id: str) -> tuple[str, str]:
    """从注册表获取 AppID + AppSecret"""
    reg = get_registry()
    cred = reg.get_credential(account_id) if account_id else None
    if not cred or not cred.get("appid") or not cred.get("secret"):
        raise AuthError("未配置官方 API 凭证，请先通过 /login/official 导入 AppID + AppSecret")
    return cred["appid"], cred["secret"]


@internal_router.post("/login/official",
                      summary="官方 API 登录 (AppID + AppSecret)",
                      description="通过 AppID + AppSecret 获取 access_token，适用于已认证公众号/服务号。"
                                  "可获取全量粉丝列表、文章数据统计、用户分析等。")
async def login_official(
    appid: str = Query(..., description="公众号 AppID"),
    secret: str = Query(..., description="公众号 AppSecret"),
    nickname: str = Query("", description="账号昵称（可选）"),
):
    """官方 API 登录：验证 AppID + AppSecret 并保存凭证"""
    from . import official_api
    try:
        # 验证凭证有效性
        info = official_api.get_account_info(appid, secret)
        reg = get_registry()
        account_id = reg.create(
            "wechat_mp",
            {"appid": appid, "secret": secret},
            identity={"appid": appid},
            nickname=nickname or f"公众号-{appid[:6]}",
        )
        return ok(data={
            "account_id": account_id,
            "valid": info.get("valid", False),
            "callback_ips": info.get("callback_ips", []),
            "message": "官方 API 凭证验证成功",
        })
    except RuntimeError as e:
        raise AuthError(str(e))


@internal_router.get("/official/verify",
                     summary="验证官方 API 凭证有效性")
async def official_verify(
    account_id: str = Query(..., description="账号 ID"),
):
    """验证官方 API 凭证是否有效"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        info = official_api.get_account_info(appid, secret)
        return ok(data=info)
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/follower-list",
                     summary="全量粉丝 openid 列表 (官方 API)",
                     description="通过官方 API 获取全部粉丝 openid（分页自动合并），每次最多返回 10000 个。")
async def official_follower_list(
    account_id: str = Query(..., description="账号 ID"),
    page: int = Query(1, ge=1, description="页码（每页 10000）"),
):
    """获取全量粉丝 openid 列表"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        # 分页获取
        next_openid = ""
        all_openids = []
        current_page = 1
        while current_page < page:
            result = official_api.get_follower_list(appid, secret, next_openid=next_openid)
            all_openids.extend(result["data"])
            next_openid = result.get("next_openid", "")
            if not next_openid or result["count"] == 0:
                break
            current_page += 1

        # 获取目标页
        result = official_api.get_follower_list(appid, secret, next_openid=next_openid)
        return ok(data={
            "total": result["total"],
            "count": result["count"],
            "page": page,
            "next_openid": result.get("next_openid", ""),
            "openids": result["data"],
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/follower-info",
                     summary="粉丝详情 (官方 API)",
                     description="获取单个粉丝详情（昵称/头像/地区/语言/关注时间等）。")
async def official_follower_info(
    account_id: str = Query(..., description="账号 ID"),
    openid: str = Query(..., description="粉丝 openid"),
):
    """获取单个粉丝详情"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        info = official_api.get_follower_info(appid, secret, openid)
        return ok(data=info)
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.post("/official/follower-batch",
                      summary="批量获取粉丝详情 (官方 API)",
                      description="批量获取粉丝详情，每次最多 100 个 openid。")
async def official_follower_batch(
    account_id: str = Query(..., description="账号 ID"),
    openids: list[str] = Query(..., description="粉丝 openid 列表（最多 100 个）", max_length=100),
):
    """批量获取粉丝详情"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        users = official_api.batch_get_follower_info(appid, secret, openids)
        return ok(data={"count": len(users), "users": users})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/article-stats",
                     summary="文章数据统计 (官方 API)",
                     description="获取图文群发每日数据（阅读/分享/收藏），最大跨度 1 天。需已认证公众号。")
async def official_article_stats(
    account_id: str = Query(..., description="账号 ID"),
    begin_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD（与 begin_date 同一天）"),
):
    """获取文章数据统计（getarticlesummary）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_article_summary(appid, secret, begin_date, end_date)
        return ok(data={"count": len(data), "articles": data})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/article-total",
                     summary="文章群发总数据 (官方 API)",
                     description="获取图文群发总数据（含多图文各篇明细），最大跨度 1 天。需已认证公众号。")
async def official_article_total(
    account_id: str = Query(..., description="账号 ID"),
    begin_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD（与 begin_date 同一天）"),
):
    """获取图文群发总数据（getarticletotal）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_article_total(appid, secret, begin_date, end_date)
        return ok(data={"count": len(data), "articles": data})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/user-analysis",
                     summary="用户分析数据 (官方 API)",
                     description="获取用户增减数据（新增/取关/净增），最大跨度 7 天。需已认证公众号。")
async def official_user_analysis(
    account_id: str = Query(..., description="账号 ID"),
    begin_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD（最大跨度 7 天）"),
):
    """获取用户分析数据（getusersummary）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_user_summary(appid, secret, begin_date, end_date)
        return ok(data={"count": len(data), "stats": data})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/user-cumulate",
                     summary="累计用户数据 (官方 API)",
                     description="获取累计关注用户数，最大跨度 7 天。需已认证公众号。")
async def official_user_cumulate(
    account_id: str = Query(..., description="账号 ID"),
    begin_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD（最大跨度 7 天）"),
):
    """获取累计用户数据（getusercumulate）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_user_cumulate(appid, secret, begin_date, end_date)
        return ok(data={"count": len(data), "stats": data})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/freepublish-list",
                     summary="已发布消息列表 (官方 API)",
                     description="freepublish/batchget：获取已成功发布的消息列表，每次最多 20 条。"
                                 "默认 no_content=1 不返回正文。")
async def official_freepublish_list(
    account_id: str = Query(..., description="账号 ID"),
    offset: int = Query(0, ge=0, description="偏移量"),
    count: int = Query(20, ge=1, le=20, description="数量（1-20）"),
    no_content: int = Query(1, ge=0, le=1, description="1=不返回正文，0=返回正文"),
):
    """获取已发布消息列表（freepublish/batchget）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_freepublish_batch(appid, secret, offset, count, no_content)
        if data.get("item_count", 0) == 0 and offset == 0:
            return ok(data={
                **data,
                "_note": "暂无已发布内容（batchget 仅含未开启群发通知的发布记录，或账号尚未发布）",
            })
        return ok(data=data)
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/freepublish-article",
                     summary="已发布图文详情 (官方 API)",
                     description="freepublish/getarticle：按 article_id 获取已发布图文完整内容。")
async def official_freepublish_article(
    account_id: str = Query(..., description="账号 ID"),
    article_id: str = Query(..., description="发布记录 article_id（batchget 返回）"),
):
    """获取已发布图文详情（freepublish/getarticle）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_freepublish_article(appid, secret, article_id.strip())
        if not data.get("news_items"):
            return ok(data={
                **data,
                "_note": f"article_id={article_id} 未返回图文条目（可能已删除或 ID 无效）",
            })
        return ok(data=data)
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/article-total-detail",
                     summary="发表内容详细数据 (官方 API)",
                     description="getarticletotaldetail：按发表日期查询单篇文章指标。"
                                 "仅支持 1 天范围；数据自 2025-11-01 起有效。")
async def official_article_total_detail(
    account_id: str = Query(..., description="账号 ID"),
    begin_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD（须与 begin_date 同一天）"),
):
    """获取发表内容详细数据（getarticletotaldetail）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_article_total_detail(appid, secret, begin_date, end_date)
        if not data:
            return ok(data={
                "count": 0,
                "articles": [],
                "_note": f"{begin_date} 当日无发表内容或统计尚未生成（数据自 2025-11-01 起）",
            })
        return ok(data={"count": len(data), "articles": data})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/biz-summary",
                     summary="发表内容概况总数据 (官方 API)",
                     description="getbizsummary：账号级发表内容汇总，日期范围最长 30 天。"
                                 "数据自 2025-11-01 起有效。")
async def official_biz_summary(
    account_id: str = Query(..., description="账号 ID"),
    begin_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD（最大跨度 30 天）"),
):
    """获取发表内容概况总数据（getbizsummary）"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_biz_summary(appid, secret, begin_date, end_date)
        if not data:
            return ok(data={
                "count": 0,
                "stats": [],
                "_note": f"{begin_date}~{end_date} 无概况数据（数据自 2025-11-01 起）",
            })
        return ok(data={"count": len(data), "stats": data})
    except RuntimeError as e:
        raise UpstreamError(str(e))


@internal_router.get("/official/material-list",
                     summary="素材列表 (官方 API)",
                     description="获取公众号素材列表（图文/图片/语音/视频），每次最多 20 条。")
async def official_material_list(
    account_id: str = Query(..., description="账号 ID"),
    media_type: str = Query("news", description="素材类型: news/image/voice/video"),
    offset: int = Query(0, ge=0, description="偏移量"),
    count: int = Query(20, ge=1, le=20, description="数量（1-20）"),
):
    """获取素材列表"""
    from . import official_api
    try:
        appid, secret = _get_official_credential(account_id)
        data = official_api.get_material_list(appid, secret, media_type, offset, count)
        return ok(data=data)
    except RuntimeError as e:
        raise UpstreamError(str(e))
