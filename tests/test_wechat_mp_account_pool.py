from __future__ import annotations

import asyncio

import pytest

from platforms.wechat_mp import account_pool, router


class FakeRegistry:
    def __init__(self):
        self.records = [
            {"account_id": "account-a", "status": "active", "last_alive": ""},
            {"account_id": "account-b", "status": "active", "last_alive": ""},
        ]
        self.credentials = {
            "account-a": {"cookie": "cookie-a", "token": "token-a"},
            "account-b": {"cookie": "cookie-b", "token": "token-b"},
        }
        self.expired: list[str] = []
        self.touched: list[str] = []

    def list_by_platform(self, platform: str):
        assert platform == "wechat_mp"
        return list(self.records)

    def get_credential(self, account_id: str):
        return self.credentials.get(account_id)

    def mark_expired(self, account_id: str):
        self.expired.append(account_id)

    def touch(self, account_id: str):
        self.touched.append(account_id)


def test_pool_skips_account_in_resource_cooldown(monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setattr(account_pool, "get_registry", lambda: registry)
    monkeypatch.setattr(
        account_pool,
        "get_active_cooldown",
        lambda resource, account_name, session: (
            {"until_text": "稍后"} if account_name == "account-a" else None
        ),
    )

    selected = account_pool.select_accounts("searchbiz")

    assert [item.account_id for item in selected] == ["account-b"]


def test_pool_switches_once_after_frequency_control(monkeypatch):
    registry = FakeRegistry()
    cooldowns: list[tuple[str, str]] = []
    calls: list[str] = []
    monkeypatch.setattr(account_pool, "get_registry", lambda: registry)
    monkeypatch.setattr(account_pool, "get_active_cooldown", lambda *args: None)
    monkeypatch.setattr(
        account_pool,
        "set_cooldown",
        lambda resource, account_name, session, wait_seconds, reason: cooldowns.append(
            (resource, account_name)
        ),
    )
    monkeypatch.setattr(account_pool.time, "sleep", lambda seconds: None)

    def operation(session):
        calls.append(session["token"])
        if session["token"] == "token-a":
            raise RuntimeError("公众号平台返回错误：freq control")
        return {"ok": True}

    result = account_pool.execute_with_failover("searchbiz", operation)

    assert result.data == {"ok": True}
    assert result.account_id == "account-b"
    assert calls == ["token-a", "token-b"]
    assert cooldowns == [("searchbiz", "account-a")]
    assert registry.touched == ["account-b"]


def test_pool_does_not_switch_for_business_error(monkeypatch):
    registry = FakeRegistry()
    calls = 0
    monkeypatch.setattr(account_pool, "get_registry", lambda: registry)
    monkeypatch.setattr(account_pool, "get_active_cooldown", lambda *args: None)

    def operation(session):
        nonlocal calls
        calls += 1
        raise RuntimeError("没有找到匹配公众号")

    with pytest.raises(RuntimeError, match="没有找到"):
        account_pool.execute_with_failover("searchbiz", operation)

    assert calls == 1


def test_pool_switches_for_retryable_content_failure(monkeypatch):
    registry = FakeRegistry()
    calls: list[str] = []
    monkeypatch.setattr(account_pool, "get_registry", lambda: registry)
    monkeypatch.setattr(account_pool, "get_active_cooldown", lambda *args: None)
    monkeypatch.setattr(account_pool, "set_cooldown", lambda *args, **kwargs: None)
    monkeypatch.setattr(account_pool.time, "sleep", lambda seconds: None)

    def operation(session):
        calls.append(session["token"])
        if len(calls) == 1:
            raise RuntimeError("empty_content: 正文为空")
        return {"ok": True}

    result = account_pool.execute_with_failover("article", operation)

    assert result.account_id == "account-b"
    assert calls == ["token-a", "token-b"]


def test_login_status_uses_real_probe_and_marks_expired(monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setattr(router, "get_registry", lambda: registry)
    monkeypatch.setattr(router, "_get_session", lambda account_id: registry.credentials[account_id])
    monkeypatch.setattr(
        "platforms.wechat_mp.scraper.validate_session",
        lambda cookie, token, timeout=10, check_article_api=False: {
            "valid": False,
            "expired": True,
            "message": "登录态已失效",
        },
    )

    result = asyncio.run(router.login_status(account_id="account-a"))

    assert result["data"]["logged_in"] is False
    assert registry.expired == ["account-a"]


def test_login_status_does_not_expire_account_on_network_failure(monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setattr(router, "get_registry", lambda: registry)
    monkeypatch.setattr(router, "_get_session", lambda account_id: registry.credentials[account_id])
    monkeypatch.setattr(
        "platforms.wechat_mp.scraper.validate_session",
        lambda cookie, token, timeout=10, check_article_api=False: {
            "valid": False,
            "expired": False,
            "probe_failed": True,
            "message": "微信后台连接超时",
        },
    )

    result = asyncio.run(router.login_status(account_id="account-a"))

    assert result["data"]["logged_in"] is None
    assert registry.expired == []


def test_external_search_uses_pool_when_account_is_hidden(monkeypatch):
    from platforms.wechat_mp import external_api, external_router

    captured: dict = {}

    def fake_execute(resource, operation, account_id="", cookie="", token=""):
        captured.update(
            resource=resource,
            account_id=account_id,
            cookie=cookie,
            token=token,
        )
        return operation({"cookie": "pool-cookie", "token": "pool-token"})

    monkeypatch.setattr(external_router, "execute_with_session", fake_execute)
    monkeypatch.setattr(
        external_router,
        "search_accounts",
        lambda keyword, session, count: {
            "keyword": keyword,
            "token": session["token"],
            "count": count,
        },
    )

    result = asyncio.run(
        external_router.ext_search_account(
            keyword="微信派",
            count=1,
            account_id="",
            x_wechat_cookie="",
            x_wechat_token="",
        )
    )

    assert captured == {
        "resource": "searchbiz",
        "account_id": "",
        "cookie": "",
        "token": "",
    }
    assert result["data"]["token"] == "pool-token"
