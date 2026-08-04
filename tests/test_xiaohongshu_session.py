# tests/test_xiaohongshu_session.py
"""小红书 Cookie 会话单元测试（不调用真实 API）。"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from app.core.account.repository import AccountRepository
from app.core.account.registry import AccountRegistry
from platforms.xiaohongshu.session import (
    REQUIRED_COOKIE_KEYS,
    get_credential_cookie,
    get_user_id_from_identity,
    looks_like_user_id,
    missing_cookie_message,
    parse_cookie_str,
    probe_self,
    validate_cookie,
)


@pytest.fixture
def repo():
    r = AccountRepository()
    with r._store.connect() as conn:
        conn.execute("DELETE FROM accounts")
        conn.commit()
    return r


@pytest.fixture
def registry(repo):
    return AccountRegistry(repository=repo)


def test_validate_cookie_detects_missing_fields():
    missing = validate_cookie("web_session=abc")
    assert "a1" in missing
    assert validate_cookie("web_session=abc; a1=xyz") == []


def test_parse_cookie_str_normalizes():
    cookies, cookie_dict = parse_cookie_str("web_session=s1; a1=a1val")
    assert cookie_dict["web_session"] == "s1"
    assert cookie_dict["a1"] == "a1val"
    assert cookies[0]["domain"] == ".xiaohongshu.com"


def test_parse_cookie_str_preserves_id_token_and_unread():
    raw = (
        "web_session=s1; a1=a1val; "
        "id_token=abc/def+ghi=; "
        "unread={%22ub%22:%226a3a%22}"
    )
    _, cookie_dict = parse_cookie_str(raw)
    assert cookie_dict["id_token"] == "abc/def+ghi="
    assert cookie_dict["unread"] == "{%22ub%22:%226a3a%22}"


def test_missing_cookie_message_includes_required():
    msg = missing_cookie_message(["a1"])
    assert "a1" in msg
    assert "web_session" in msg or "a1" in msg


def test_looks_like_user_id():
    assert looks_like_user_id("5f3a2b1c9d8e7f6a5b4c3d2e")
    assert not looks_like_user_id("12345")
    assert not looks_like_user_id("")


def test_get_credential_cookie_from_registry(registry):
    cookie = "web_session=s1; a1=a1val; webId=w1"
    aid = registry.create("xiaohongshu", {"cookie": cookie}, nickname="测试号")
    assert get_credential_cookie(aid) == cookie


def test_get_credential_cookie_rejects_missing_required(registry):
    aid = registry.create("xiaohongshu", {"cookie": "web_session=only"}, nickname="缺字段")
    with pytest.raises(Exception) as exc:
        get_credential_cookie(aid)
    assert "a1" in str(exc.value)


def test_get_user_id_from_identity(registry):
    uid = "5f3a2b1c9d8e7f6a5b4c3d2e"
    aid = registry.create(
        "xiaohongshu",
        {"cookie": "web_session=s; a1=a"},
        identity={"user_id": uid},
        nickname="x",
    )
    info = registry.get(aid)
    assert get_user_id_from_identity(info) == uid


@pytest.mark.asyncio
async def test_probe_self_persists_user_id(registry):
    cookie = "web_session=s1; a1=a1val"
    uid = "5f3a2b1c9d8e7f6a5b4c3d2e"
    aid = registry.create("xiaohongshu", {"cookie": cookie}, nickname="探活")

    mock_self = {"user_id": uid, "nickname": "昵称", "followers": 100}

    with patch(
        "platforms.xiaohongshu.session.XHSClient.get_self_info",
        new=AsyncMock(return_value=mock_self),
    ):
        result = await probe_self(aid, cookie)

    assert result["user_id"] == uid
    info = registry.get(aid)
    identity = json.loads(info["identity"])
    assert identity["user_id"] == uid
    assert info["status"] == "active"
