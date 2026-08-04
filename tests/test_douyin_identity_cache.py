from __future__ import annotations

from platforms.douyin import external_api


def test_search_user_reuses_persisted_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(external_api, "_IDENTITY_DB", tmp_path / "douyin.db")
    external_api.init_identity_db()
    calls = 0

    def fake_request(*args, **kwargs):
        nonlocal calls
        calls += 1
        return {"data": [{"user_info": {
            "sec_uid": "MS4wLjAB_cached",
            "nickname": "足球分析师",
            "unique_id": "football001",
        }}]}

    monkeypatch.setattr(external_api, "_external_request", fake_request)
    first = external_api.search_users("足球分析师", page_size=1)
    second = external_api.search_users("足球分析师", page_size=1)

    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert second["users"][0]["sec_uid"] == "MS4wLjAB_cached"
    assert calls == 1


def test_search_user_cache_matches_unique_id(tmp_path, monkeypatch):
    monkeypatch.setattr(external_api, "_IDENTITY_DB", tmp_path / "douyin.db")
    external_api.init_identity_db()
    monkeypatch.setattr(external_api, "_external_request", lambda *args, **kwargs: {
        "data": [{"user_info": {
            "sec_uid": "MS4wLjAB_uid",
            "nickname": "旅行记录员",
            "unique_id": "travel001",
        }}]
    })

    external_api.search_users("旅行记录员", page_size=1)
    result = external_api.search_users("travel001", page_size=1)

    assert result["cache_hit"] is True
    assert result["users"][0]["unique_id"] == "travel001"
