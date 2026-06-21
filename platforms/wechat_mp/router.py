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
    limit: int = Query(10, description="采集数量上限"),
):
    """批量采集公众号历史文章 (增强), 自动存入 DB"""
    import asyncio
    try:
        session = _get_session(account_id)
        from .scraper import discover_articles_by_account, collect_single_article
        from .db import save_article
        loop = asyncio.get_running_loop()
        preview = await loop.run_in_executor(
            None, discover_articles_by_account, account_name, session, limit, set()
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
    """检查微信公众平台登录状态"""
    try:
        session = _get_session(account_id)
        if session and session.get("token") and session.get("cookie"):
            return ok(data={"logged_in": True, "message": "已登录"})
    except Exception:
        pass
    return ok(data={"logged_in": False, "message": "未登录"})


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
