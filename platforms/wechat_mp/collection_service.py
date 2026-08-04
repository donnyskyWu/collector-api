"""微信公众号按作者采集服务，隐藏账号选择和故障转移。"""

from __future__ import annotations

import logging
from typing import Any

from .account_pool import execute_with_failover
from .db import get_article_urls, record_article_failure, save_article
from .external_api import list_articles
from .scraper import (
    collect_single_article,
    discover_articles_by_account_authenticated,
    discover_official_account_identity,
)

logger = logging.getLogger("collector.wechat_mp.collection")


def _collect_article_with_pool(url: str, account_name: str) -> dict[str, Any]:
    def operation(session):
        result = collect_single_article(url, session=session)
        if not result.get("ok"):
            category = result.get("failure_category", "content_error")
            raise RuntimeError(f"{category}: {result.get('error', '文章正文采集失败')}")
        article = result.get("article")
        if not isinstance(article, dict):
            raise RuntimeError("empty_content: 文章正文为空")
        article = dict(article)
        article["account_name"] = account_name
        return article

    return execute_with_failover("article", operation).data


def collect_author_articles(account_name: str, limit: int = 10) -> dict[str, Any]:
    """解析公众号身份、发现增量文章并下载入库。"""
    name = str(account_name).strip()
    count_limit = int(limit)
    if not name:
        raise ValueError("公众号名称不能为空")
    if count_limit < 1 or count_limit > 100:
        raise ValueError("采集数量必须在1到100之间")

    identity_result = execute_with_failover(
        "searchbiz",
        lambda session: discover_official_account_identity(name, session),
    )
    if not identity_result.data:
        raise RuntimeError(f"没有找到公众号：{name}")

    known_urls = get_article_urls(name)
    discovery_result = execute_with_failover(
        "appmsg",
        lambda session: (
            discover_articles_by_account_authenticated(
                name,
                session,
                limit=count_limit,
                known_urls=known_urls,
            ),
            session,
        ),
    )
    preview, session = discovery_result.data
    results = list(preview.get("results") or [])
    articles: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for item in results[:count_limit]:
        url = str(item.get("url") or "")
        if not url:
            continue
        try:
            article = _collect_article_with_pool(url, name)
            if article:
                save_article(article, account_name=name)
                articles.append(article)
            else:
                failures.append({"url": url, "error": "文章正文采集失败"})
        except Exception as exc:
            logger.warning("公众号 %s 文章采集失败 %s：%s", name, url, exc)
            message = str(exc)
            category = message.split(":", 1)[0] if ":" in message else "content_error"
            terminal = category == "article_unavailable"
            record_article_failure(url, name, category, message, terminal=terminal)
            failures.append({"url": url, "error": message, "error_category": category})

    return {
        "account_name": name,
        "status": "completed",
        "stop_reason": preview.get("stop_reason", "exhausted"),
        "identity_source": preview.get("identity_source", ""),
        "total": len(results),
        "collected": len(articles),
        "failed": len(failures),
        "articles": articles[:5],
        "failures": failures[:5],
    }


def search_and_collect_author_articles(
    account_name: str,
    fakeid: str,
    keyword: str,
    limit: int = 10,
) -> dict[str, Any]:
    """在指定公众号内按关键词筛选并下载文章。"""
    name = str(account_name).strip()
    target_fakeid = str(fakeid).strip()
    query = str(keyword).strip()
    if not name or not target_fakeid or not query:
        raise ValueError("account_name、fakeid、keyword均不能为空")
    if limit < 1 or limit > 100:
        raise ValueError("采集数量必须在1到100之间")

    result = execute_with_failover(
        "appmsg",
        lambda session: (
            list_articles(target_fakeid, session, offset=0, count=min(limit, 20), keyword=query),
            session,
        ),
    )
    listing, session = result.data
    articles: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for item in listing.get("articles", [])[:limit]:
        url = str(item.get("url") or "")
        if not url:
            continue
        try:
            article = _collect_article_with_pool(url, name)
            if article:
                article["keyword"] = query
                save_article(article, account_name=name)
                articles.append(article)
            else:
                failures.append({"url": url, "error": "文章正文采集失败"})
        except Exception as exc:
            message = str(exc)
            category = message.split(":", 1)[0] if ":" in message else "content_error"
            terminal = category == "article_unavailable"
            record_article_failure(url, name, category, message, terminal=terminal)
            failures.append({"url": url, "error": message, "error_category": category})
    return {
        "account_name": name,
        "fakeid": target_fakeid,
        "keyword": query,
        "total": listing.get("total", 0),
        "matched": len(listing.get("articles", [])),
        "collected": len(articles),
        "failed": len(failures),
        "articles": articles[:5],
        "failures": failures[:5],
    }
