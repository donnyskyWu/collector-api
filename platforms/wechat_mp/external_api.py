"""微信公众号外部竞品采集 — 复用 internal client，支持 Header/环境变量注入运营会话。"""

from __future__ import annotations

import os
from typing import Any, Callable

from app.core.account.registry import get_registry

from .account_pool import execute_with_failover


def _session_from_env() -> dict[str, str] | None:
    cookie = os.environ.get("WECHAT_MP_COOKIE", "").strip()
    token = os.environ.get("WECHAT_MP_TOKEN", "").strip()
    if cookie and token:
        return {"cookie": cookie, "token": token}
    return None


def resolve_session(
    account_id: str = "",
    cookie: str = "",
    token: str = "",
) -> dict[str, str]:
    """解析运营公众号会话：account_id > 请求头 > 环境变量 > 默认 registry。"""
    if account_id:
        reg = get_registry()
        cred = reg.get_credential(account_id)
        if cred and cred.get("cookie") and cred.get("token"):
            return {"cookie": cred["cookie"], "token": cred["token"]}
        raise RuntimeError(f"账号 {account_id} 无有效公众号 cookie/token")

    if cookie and token:
        return {"cookie": cookie, "token": token}

    env_sess = _session_from_env()
    if env_sess:
        return env_sess

    reg = get_registry()
    for acct in reg.list_by_platform("wechat_mp"):
        cred = reg.get_credential(acct["account_id"])
        if cred and cred.get("cookie") and cred.get("token"):
            return {"cookie": cred["cookie"], "token": cred["token"]}
    raise RuntimeError("未找到公众号运营会话，请配置 account_id / X-WeChat-Cookie+Token / WECHAT_MP_COOKIE+TOKEN")


def execute_with_session(
    resource: str,
    operation: Callable[[dict[str, str]], Any],
    account_id: str = "",
    cookie: str = "",
    token: str = "",
) -> Any:
    """显式会话直接执行；普通调用自动从账号池选择并有限切换。"""
    if account_id or (cookie and token) or _session_from_env():
        return operation(resolve_session(account_id, cookie, token))
    return execute_with_failover(resource, operation).data


def search_accounts(keyword: str, session: dict[str, str], count: int = 5) -> dict[str, Any]:
    from .client import search_account as _search
    return _search(keyword, session, count=count)


def list_articles(
    fakeid: str,
    session: dict[str, str],
    offset: int = 0,
    count: int = 20,
    keyword: str = "",
) -> dict[str, Any]:
    from .client import get_articles_list as _articles
    result = _articles(
        fakeid,
        session,
        begin=offset,
        count=min(count, 20),
        keyword=keyword,
    )
    return {
        "total": result.get("total", 0),
        "fakeid": fakeid,
        "articles": result.get("list", []),
        "cursor": str(offset + len(result.get("list", []))),
        "keyword": keyword,
    }


def search_content_by_keyword(keyword: str, session: dict[str, str], account_limit: int = 3, articles_per_account: int = 10) -> dict[str, Any]:
    """关键词：先搜公众号，再拉各号近期文章（竞品监测常用）。"""
    accounts = search_accounts(keyword, session, count=account_limit)
    merged_articles: list[dict] = []
    for acct in accounts.get("list", []):
        fakeid = acct.get("fakeid", "")
        if not fakeid:
            continue
        arts = list_articles(fakeid, session, offset=0, count=articles_per_account)
        for art in arts.get("articles", []):
            if isinstance(art, dict):
                art = dict(art)
                art["_account_nickname"] = acct.get("nickname", "")
                art["_account_fakeid"] = fakeid
                merged_articles.append(art)
    return {
        "keyword": keyword,
        "accounts": accounts.get("list", []),
        "total": len(merged_articles),
        "articles": merged_articles,
    }


def search_content_with_pool(
    keyword: str,
    account_limit: int = 3,
    articles_per_account: int = 10,
) -> dict[str, Any]:
    """搜索与文章列表分别调度，避免一个资源频控拖累另一个资源。"""
    accounts = execute_with_failover(
        "searchbiz",
        lambda session: search_accounts(keyword, session, count=account_limit),
    ).data
    merged_articles: list[dict] = []
    for account in accounts.get("list", []):
        fakeid = account.get("fakeid", "")
        if not fakeid:
            continue
        article_result = execute_with_failover(
            "appmsg",
            lambda session, current_fakeid=fakeid: list_articles(
                current_fakeid,
                session,
                offset=0,
                count=articles_per_account,
            ),
        ).data
        for article in article_result.get("articles", []):
            if isinstance(article, dict):
                item = dict(article)
                item["_account_nickname"] = account.get("nickname", "")
                item["_account_fakeid"] = fakeid
                merged_articles.append(item)
    return {
        "keyword": keyword,
        "accounts": accounts.get("list", []),
        "total": len(merged_articles),
        "articles": merged_articles,
    }
