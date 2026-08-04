from __future__ import annotations

import asyncio

from platforms.wechat_mp import client, scraper


SESSION = {"token": "123", "cookie": "wxuin=test; data_ticket=test"}


def test_search_account_reuses_persisted_exact_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(scraper, "STATE_FILE", tmp_path / "runtime.json")
    scraper.remember_account_identity(
        "微信派",
        {
            "nickname": "微信派",
            "alias": "wx-pai",
            "fakeid": "cached-fakeid",
            "match_type": "exact",
        },
    )
    request_count = 0

    def fake_request(*args, **kwargs):
        nonlocal request_count
        request_count += 1
        return {"total": 0, "list": []}

    monkeypatch.setattr(client, "_safe_request", fake_request)

    result = client.search_account("微信派", session=SESSION, count=5)

    assert request_count == 0
    assert result["list"][0]["fakeid"] == "cached-fakeid"
    assert result["cache_hit"] is True


def test_search_account_persists_exact_network_result(tmp_path, monkeypatch):
    monkeypatch.setattr(scraper, "STATE_FILE", tmp_path / "runtime.json")
    request_count = 0

    def fake_request(*args, **kwargs):
        nonlocal request_count
        request_count += 1
        return {
            "total": 1,
            "list": [
                {
                    "fakeid": "network-fakeid",
                    "nickname": "微信派",
                    "alias": "wx-pai",
                    "service_type": 1,
                }
            ],
        }

    monkeypatch.setattr(client, "_safe_request", fake_request)

    first = client.search_account("微信派", session=SESSION, count=5)
    second = client.search_account("微信派", session=SESSION, count=5)

    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert request_count == 1


def test_discovery_stops_after_limit(monkeypatch):
    requested_begins: list[int] = []

    monkeypatch.setattr(
        scraper,
        "discover_official_account_identity",
        lambda *args, **kwargs: {
            "fakeid": "fakeid",
            "nickname": "微信派",
            "alias": "wx-pai",
            "identity_source": "cache",
        },
    )

    def fake_request(path, params, cookie, **kwargs):
        begin = int(params["begin"])
        requested_begins.append(begin)
        if begin > 0:
            return {"app_msg_list": []}
        return {
            "app_msg_list": [
                {
                    "title": f"文章-{begin + index}",
                    "link": f"https://mp.weixin.qq.com/s/{begin + index}",
                    "update_time": 1,
                }
                for index in range(5)
            ]
        }

    monkeypatch.setattr(
        scraper,
        "wechat_public_request_with_freq_control_window",
        fake_request,
    )

    result = scraper.discover_articles_by_account_authenticated(
        "微信派", SESSION, limit=1
    )

    assert requested_begins == [0]
    assert len(result["results"]) == 1
    assert result["stop_reason"] == "limit_reached"


def test_safe_request_stops_after_first_frequency_control(monkeypatch):
    request_count = 0
    cooldowns: list[tuple[str, str]] = []

    monkeypatch.setattr(client._rate_limiter, "wait", lambda account_name: None)
    monkeypatch.setattr(
        client._rate_limiter,
        "is_on_cooldown",
        lambda account_name: False,
    )
    monkeypatch.setattr(
        client._rate_limiter,
        "mark_cooldown",
        lambda account_name, wait_seconds: cooldowns.append(
            (account_name, str(wait_seconds))
        ),
    )
    monkeypatch.setattr(client._rate_limiter, "wait_on_error", lambda attempt: None)

    def frequency_control(*args, **kwargs):
        nonlocal request_count
        request_count += 1
        raise RuntimeError("公众号平台返回错误：freq control")

    monkeypatch.setattr(client, "wechat_public_request", frequency_control)

    try:
        client._safe_request(
            "/cgi-bin/searchbiz",
            {"token": "123"},
            "cookie",
            account_name="微信派",
            retries=3,
        )
    except RuntimeError as exc:
        assert "频控" in str(exc)
    else:
        raise AssertionError("频控时必须立即失败")

    assert request_count == 1
    assert cooldowns == [("微信派", "300")]


def test_article_collect_passes_known_urls_to_discovery(monkeypatch):
    from platforms.wechat_mp import db, router

    captured: dict = {}

    monkeypatch.setattr(
        router,
        "_get_session",
        lambda account_id: SESSION,
    )
    monkeypatch.setattr(
        db,
        "get_article_urls",
        lambda account_name: {"https://mp.weixin.qq.com/s/already-known"},
    )

    def fake_discovery(account_name, session, limit, known_urls):
        captured["known_urls"] = known_urls
        return {"results": [], "stop_reason": "known_url_hit"}

    monkeypatch.setattr(scraper, "discover_articles_by_account", fake_discovery)

    result = asyncio.run(
        router.article_collect(account_name="微信派", account_id="account", limit=10)
    )

    assert captured["known_urls"] == {
        "https://mp.weixin.qq.com/s/already-known"
    }
    assert result["data"]["stop_reason"] == "known_url_hit"


def test_wechat_keepalive_skips_probe_inside_interval(monkeypatch):
    from platforms.wechat_mp import keepalive

    now = [1000.0]
    calls = 0

    def fake_validate(*args, **kwargs):
        nonlocal calls
        calls += 1
        return {"valid": True, "expired": False}

    monkeypatch.setattr(keepalive.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(scraper, "validate_session", fake_validate)
    strategy = keepalive.WechatMpKeepAlive(min_probe_interval_seconds=3600)
    credential = {"token": "123", "cookie": "cookie"}

    assert strategy.keepalive("account-1", credential) is True
    now[0] += 60
    assert strategy.keepalive("account-1", credential) is True
    assert calls == 1


def test_wechat_keepalive_preserves_account_on_network_failure(monkeypatch):
    from platforms.wechat_mp import keepalive

    monkeypatch.setattr(
        scraper,
        "validate_session",
        lambda *args, **kwargs: {
            "valid": False,
            "expired": False,
            "probe_failed": True,
        },
    )
    strategy = keepalive.WechatMpKeepAlive(min_probe_interval_seconds=0)

    assert strategy.keepalive(
        "account-1", {"token": "123", "cookie": "cookie"}
    ) is True


def test_unavailable_article_is_not_classified_as_retryable(monkeypatch):
    assert scraper.classify_failure("文章不可访问：该内容暂时无法查看或已被删除。") == "article_unavailable"
