"""微信公众号 official_api 响应解析单元测试（mock HTTP，无真实 AppID）。"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from platforms.wechat_mp import official_api


@pytest.fixture(autouse=True)
def clear_token_cache():
    official_api._token_cache.clear()
    yield
    official_api._token_cache.clear()


def _mock_token():
    official_api._token_cache["appid_test"] = {
        "access_token": "tok_test",
        "expires_at": 9_999_999_999,
    }


@patch("platforms.wechat_mp.official_api.httpx.Client")
def test_get_freepublish_batch_parses_items(mock_client_cls):
    _mock_token()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "errcode": 0,
        "total_count": 1,
        "item_count": 1,
        "item": [{
            "article_id": "ART001",
            "update_time": 1700100000,
            "content": {
                "news_item": [{
                    "title": "标题A",
                    "digest": "摘要",
                    "url": "https://mp.weixin.qq.com/s/a",
                    "thumb_url": "https://example.com/t.png",
                }],
            },
        }],
    }
    mock_client_cls.return_value.__enter__.return_value.post.return_value = mock_resp

    result = official_api.get_freepublish_batch("appid_test", "secret", offset=0, count=10)

    assert result["total_count"] == 1
    assert len(result["items"]) == 1
    item = result["items"][0]
    assert item["article_id"] == "ART001"
    assert item["news_items"][0]["title"] == "标题A"


@patch("platforms.wechat_mp.official_api.httpx.Client")
def test_get_article_total_detail_parses_detail_list(mock_client_cls):
    _mock_token()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "errcode": 0,
        "list": [{
            "ref_date": "2026-06-24",
            "msgid": "2247490098_1",
            "title": "标题",
            "content_url": "https://mp.weixin.qq.com/s/x",
            "detail_list": [{
                "stat_date": "2026-06-24",
                "read_user": 100,
                "share_user": 5,
                "like_user": 3,
                "zaikan_user": 2,
                "comment_count": 1,
            }],
        }],
    }
    mock_client_cls.return_value.__enter__.return_value.post.return_value = mock_resp

    rows = official_api.get_article_total_detail("appid_test", "secret", "2026-06-24", "2026-06-24")

    assert len(rows) == 1
    assert rows[0]["msgid"] == "2247490098_1"
    assert rows[0]["detail_list"][0]["read_user"] == 100


@patch("platforms.wechat_mp.official_api.httpx.Client")
def test_get_biz_summary_parses_aggregate(mock_client_cls):
    _mock_token()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "errcode": 0,
        "list": [{
            "ref_date": "2026-06-24",
            "detail": {
                "read_user": 5000,
                "share_user": 120,
                "send_page_count": 3,
            },
        }],
    }
    mock_client_cls.return_value.__enter__.return_value.post.return_value = mock_resp

    rows = official_api.get_biz_summary("appid_test", "secret", "2026-06-01", "2026-06-24")

    assert len(rows) == 1
    assert rows[0]["read_user"] == 5000
    assert rows[0]["send_page_count"] == 3
