"""全局 HTTPX 连接池（连接复用，减少 TCP 建拆开销）

所有平台共享同一组 httpx.AsyncClient 实例，
避免每个请求都新建 TCP 连接。
"""

from __future__ import annotations
import httpx
import logging

logger = logging.getLogger("collector.http")

_shared_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """获取全局共享 httpx 客户端（懒初始化，带连接池）"""
    global _shared_client
    if _shared_client is None:
        limits = httpx.Limits(
            max_keepalive_connections=20,
            max_connections=100,
            keepalive_expiry=30.0,
        )
        _shared_client = httpx.AsyncClient(
            limits=limits,
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=True,
        )
        logger.info("全局 HTTPX 连接池已创建 (max=100, keepalive=20)")
    return _shared_client


async def close_client():
    """关闭全局客户端"""
    global _shared_client
    if _shared_client:
        await _shared_client.aclose()
        _shared_client = None
        logger.info("全局 HTTPX 连接池已关闭")


def get_sync_client() -> httpx.Client:
    """获取全局同步客户端"""
    global _shared_client
    # 对于同步场景，创建一次性客户端
    return httpx.Client(
        limits=httpx.Limits(max_keepalive_connections=10, max_connections=50),
        timeout=httpx.Timeout(20.0, connect=10.0),
    )
