"""微信公众号 external 路由 — 竞品账号/文章/关键词搜索。"""

from __future__ import annotations

import json
from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from app.core.exceptions import ParamError, UpstreamError
from app.models.common import ok

from .external_api import (
    execute_with_session,
    list_articles,
    resolve_session,
    search_accounts,
    search_content_by_keyword,
    search_content_with_pool,
)

external_router = APIRouter(prefix="/api/v1/external/wechat-mp", tags=["公众号-外部"])


@external_router.get("/articles/search", summary="搜索本地已采集公众号文章")
async def search_local_articles(
    keyword: str = Query(..., min_length=1, max_length=128, description="文章关键词"),
    account_name: str = Query("", max_length=128, description="可选公众号名称"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    from .db import search_articles

    try:
        result = search_articles(keyword, account_name, page, page_size)
    except ValueError as e:
        raise ParamError(str(e))
    items = []
    for article in result.pop("articles", []):
        content_text = str(article.get("content_text") or "")
        items.append({
            "id": article.get("id"),
            "title": article.get("title", ""),
            "url": article.get("url", ""),
            "account_name": article.get("account_name", ""),
            "author": article.get("author", ""),
            "publish_time": article.get("publish_time", ""),
            "summary": article.get("summary", ""),
            "content_preview": content_text[:300],
        })
    result["articles"] = items
    return ok(data=result)


class AuthorCollectRequest(BaseModel):
    account_name: str = Field(..., min_length=1, max_length=128, description="公众号名称")
    limit: int = Field(10, ge=1, le=100, description="本次最多采集的新文章数")


class AuthorSubscriptionRequest(BaseModel):
    account_name: str = Field(..., min_length=1, max_length=128, description="公众号名称")
    fakeid: str = Field("", max_length=256, description="可选公众号fakeid")
    sync_interval_minutes: int = Field(360, ge=10, le=43200, description="同步周期分钟")
    sync_limit: int = Field(10, ge=1, le=100, description="每次最多采集的新文章数")


class AuthorSubscriptionUpdate(BaseModel):
    enabled: bool | None = Field(None, description="是否启用定时同步")
    sync_interval_minutes: int | None = Field(None, ge=10, le=43200)
    sync_limit: int | None = Field(None, ge=1, le=100)


@external_router.post("/authors", summary="注册公众号作者订阅")
async def register_author(body: AuthorSubscriptionRequest):
    from .author_subscriptions import get_author_repository

    author, created = get_author_repository().register(
        body.account_name,
        body.sync_interval_minutes,
        body.sync_limit,
        body.fakeid,
    )
    return ok(data={**author, "created": created})


@external_router.get("/authors", summary="获取公众号作者订阅列表")
async def list_authors():
    from .author_subscriptions import get_author_repository
    return ok(data=get_author_repository().list_all())


@external_router.patch("/authors/{author_id}", summary="修改公众号作者订阅")
async def update_author(author_id: str, body: AuthorSubscriptionUpdate):
    from app.core.exceptions import NotFoundError
    from .author_subscriptions import get_author_repository

    try:
        author = get_author_repository().update(
            author_id,
            body.enabled,
            body.sync_interval_minutes,
            body.sync_limit,
        )
    except KeyError:
        raise NotFoundError("公众号作者不存在")
    return ok(data=author)


@external_router.post("/authors/{author_id}/sync", summary="立即同步公众号作者")
async def sync_author(author_id: str):
    from app.core.exceptions import NotFoundError
    from .author_subscriptions import get_author_repository
    from .task_queue import get_task_worker

    repository = get_author_repository()
    author = repository.get(author_id)
    if not author:
        raise NotFoundError("公众号作者不存在")
    task, created = get_task_worker().repository.enqueue(
        author["account_name"], author["sync_limit"]
    )
    repository.mark_queued(author["account_name"], task["task_id"])
    return ok(data={
        "author_id": author_id,
        "task_id": task["task_id"],
        "status": task["status"],
        "merged": not created,
    })


class AuthorArticleSearchRequest(BaseModel):
    account_name: str = Field(..., min_length=1, max_length=128, description="公众号名称")
    fakeid: str = Field(..., min_length=1, max_length=256, description="公众号fakeid")
    keyword: str = Field(..., min_length=1, max_length=128, description="文章关键词")
    limit: int = Field(10, ge=1, le=20, description="本次最多筛选并采集的文章数")


@external_router.post("/authors/articles/search", summary="在指定公众号内搜索并采集文章")
async def search_and_collect_author_articles(body: AuthorArticleSearchRequest):
    import asyncio
    from .collection_service import search_and_collect_author_articles as collect

    try:
        data = await asyncio.to_thread(
            collect,
            body.account_name,
            body.fakeid,
            body.keyword,
            body.limit,
        )
        return ok(data=data)
    except ValueError as e:
        raise ParamError(str(e))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.post("/authors/collect", summary="按公众号作者提交采集任务")
async def collect_author(body: AuthorCollectRequest):
    from .task_queue import get_task_worker

    task, created = get_task_worker().repository.enqueue(body.account_name, body.limit)
    return ok(data={
        "task_id": task["task_id"],
        "account_name": task["account_name"],
        "status": task["status"],
        "merged": not created,
    })


@external_router.get("/tasks/{task_id}", summary="查询公众号采集任务")
async def get_collect_task(task_id: str):
    from app.core.exceptions import NotFoundError
    from .task_queue import get_task_worker

    task = get_task_worker().repository.get(task_id)
    if not task:
        raise NotFoundError("公众号采集任务不存在")
    try:
        result = json.loads(task.get("result") or "{}")
    except (TypeError, json.JSONDecodeError):
        result = {}
    return ok(data={
        "task_id": task["task_id"],
        "account_name": task["account_name"],
        "limit": task["limit_count"],
        "status": task["status"],
        "result": result,
        "error": task.get("error", ""),
        "next_attempt_at": task.get("next_attempt_at", ""),
        "created_at": task["created_at"],
        "updated_at": task["updated_at"],
    })


@external_router.get("/search-account", summary="关键词搜索公众号")
async def ext_search_account(
    keyword: str = Query(..., description="公众号名称关键词"),
    count: int = Query(5, ge=1, le=20),
    account_id: str = Query("", description="运营会话账号ID（可选）"),
    x_wechat_cookie: str = Header("", alias="X-WeChat-Cookie"),
    x_wechat_token: str = Header("", alias="X-WeChat-Token"),
):
    try:
        data = execute_with_session(
            "searchbiz",
            lambda session: search_accounts(keyword, session, count=count),
            account_id,
            x_wechat_cookie,
            x_wechat_token,
        )
        return ok(data=data)
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/user-articles", summary="竞品公众号文章列表")
async def ext_user_articles(
    fakeid: str = Query(..., description="公众号 fakeid"),
    cursor: str = Query("0", description="分页偏移"),
    page_size: int = Query(20, ge=1, le=20),
    keyword: str = Query("", description="仅在该公众号文章标题/摘要中筛选"),
    account_id: str = Query("", description="运营会话账号ID（可选）"),
    x_wechat_cookie: str = Header("", alias="X-WeChat-Cookie"),
    x_wechat_token: str = Header("", alias="X-WeChat-Token"),
):
    try:
        offset = int(cursor) if str(cursor).isdigit() else 0
        data = execute_with_session(
            "appmsg",
            lambda session: list_articles(
                fakeid,
                session,
                offset=offset,
                count=page_size,
                keyword=keyword,
            ),
            account_id,
            x_wechat_cookie,
            x_wechat_token,
        )
        return ok(data=data)
    except ValueError:
        raise ParamError("cursor 须为数字")
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/search-content", summary="关键词搜索竞品文章")
async def ext_search_content(
    keyword: str = Query(..., description="搜索关键词"),
    account_limit: int = Query(3, ge=1, le=10),
    articles_per_account: int = Query(10, ge=1, le=20),
    account_id: str = Query("", description="运营会话账号ID（可选）"),
    x_wechat_cookie: str = Header("", alias="X-WeChat-Cookie"),
    x_wechat_token: str = Header("", alias="X-WeChat-Token"),
):
    try:
        if account_id or (x_wechat_cookie and x_wechat_token):
            session = resolve_session(account_id, x_wechat_cookie, x_wechat_token)
            data = search_content_by_keyword(
                keyword,
                session,
                account_limit=account_limit,
                articles_per_account=articles_per_account,
            )
        else:
            data = search_content_with_pool(
                keyword,
                account_limit=account_limit,
                articles_per_account=articles_per_account,
            )
        return ok(data=data)
    except RuntimeError as e:
        raise UpstreamError(str(e))
