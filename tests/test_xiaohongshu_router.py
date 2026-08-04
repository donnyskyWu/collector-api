# tests/test_xiaohongshu_router.py
"""小红书 router 字段映射单元测试。"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from platforms.xiaohongshu.router import (
    _normalize_follower_count,
    follower_stats,
    video_list,
)


def test_normalize_follower_count_reads_followers_and_zero():
    assert _normalize_follower_count({"followers": 0}) == 0
    assert _normalize_follower_count({"followers": 128}) == 128
    assert _normalize_follower_count({"fans_count": 99}) == 99
    assert _normalize_follower_count({"nickname": "x"}) is None


@pytest.mark.asyncio
async def test_follower_stats_maps_followers_to_total_followers():
    mock_info = {
        "user_id": "67b98709000000000e011ef0",
        "nickname": "昵称",
        "followers": 321,
        "guest": False,
    }
    with patch(
        "platforms.xiaohongshu.router.user_service.get_self_info",
        new=AsyncMock(return_value=mock_info),
    ):
        resp = await follower_stats(account_id="acc_xiaohongshu_test")

    data = resp["data"]
    assert data["total_followers"] == 321
    assert data["fans_count"] == 321
    assert data["follower_count"] == 321


@pytest.mark.asyncio
async def test_follower_stats_preserves_zero_followers():
    mock_info = {
        "user_id": "67b98709000000000e011ef0",
        "nickname": "昵称",
        "followers": 0,
        "guest": False,
    }
    with patch(
        "platforms.xiaohongshu.router.user_service.get_self_info",
        new=AsyncMock(return_value=mock_info),
    ):
        resp = await follower_stats(account_id="acc_xiaohongshu_test")

    data = resp["data"]
    assert data["total_followers"] == 0
    assert data["fans_count"] == 0


@pytest.mark.asyncio
async def test_video_list_surfaces_user_posted_error():
    mock_info = {
        "user_id": "67b98709000000000e011ef0",
        "guest": False,
    }
    with patch(
        "platforms.xiaohongshu.router.user_service.get_self_info",
        new=AsyncMock(return_value=mock_info),
    ), patch(
        "platforms.xiaohongshu.router.user_service.get_user_notes",
        new=AsyncMock(return_value={"notes": [], "error": "user_posted failed"}),
    ):
        with pytest.raises(Exception) as exc:
            await video_list(account_id="acc_xiaohongshu_test")
        assert "user_posted failed" in str(exc.value)
