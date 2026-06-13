"""微信公众号 API — 对齐文档 2.1 + 保留增强"""

from __future__ import annotations
import logging
import time as time_module
import uuid
import json
from fastapi import APIRouter, HTTPException, Query, Header

from app.core.exceptions import RestrictedError, UpstreamError, AuthError
from app.core.account.registry import get_registry

logger = logging.getLogger("collector.wechat_mp")
internal_router = APIRouter(prefix="/api/v1/internal/wechat-mp", tags=["微信公众号"])


def _now_ms() -> int:
    return int(time_module.time() * 1000)


def _ok(data=None, message="success"):
    return {"code": 0, "message": message, "data": data, "request_id": "", "timestamp": _now_ms()}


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
        return _ok(data=result)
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
        return _ok(data={
            "total": result.get("total", 0),
            "articles": result.get("list", []),
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 文章详情采集 (增强) ═══════════

@internal_router.get("/article-download")
async def article_download(
    account_id: str = Query(..., description="会话账号ID"),
    url: str = Query(..., description="文章URL"),
):
    """下载单篇文章内容 (增强)"""
    try:
        session = _get_session(account_id)
        from .client import download_article as _download
        result = _download(url, session)
        return _ok(data=result)
    except RuntimeError as e:
        raise UpstreamError(str(e))


# ═══════════ 批量采集 (增强) ═══════════

@internal_router.post("/article-collect")
async def article_collect(
    account_name: str = Query(..., description="公众号名称"),
    account_id: str = Query(..., description="会话账号ID"),
    limit: int = Query(10, description="采集数量上限"),
):
    """批量采集公众号历史文章 (增强)"""
    try:
        session = _get_session(account_id)
        from .scraper import discover_articles_by_account, collect_single_article
        preview = discover_articles_by_account(account_name, session=session, limit=limit, known_urls=set())
        results = list(preview.get("results") or [])
        articles = []
        for item in results[:limit]:
            url = item.get("url", "")
            if not url:
                continue
            try:
                r = collect_single_article(url, session=session)
                if r.get("ok"):
                    articles.append(r.get("article", {}))
            except Exception:
                pass
        return _ok(data={
            "task_id": uuid.uuid4().hex[:12],
            "account_name": account_name,
            "status": "completed",
            "total": len(results),
            "collected": len(articles),
            "articles": articles[:5],
        })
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
    return _ok(data={"account_id": account_id, "message": "登录成功"})


# ═══════════ 受限端点 (文档 2.1.1 / 2.1.2 / 2.1.4) ═══════════

@internal_router.get("/follower-stats")
async def follower_stats():
    raise RestrictedError("公众号粉丝数据(当日新增/掉粉)依赖官方开放平台接口, 当前未接入")


@internal_router.get("/follower-list")
async def follower_list():
    raise RestrictedError("公众号粉丝列表依赖官方开放平台接口, 当前未接入")


@internal_router.get("/article-stats")
async def article_stats():
    raise RestrictedError("公众号文章阅读量/互动数据依赖官方后台接口, 当前未接入")
