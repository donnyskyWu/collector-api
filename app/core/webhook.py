"""Webhook 通知

账号状态变化时主动推送到配置的 Webhook URL。
替代客户端轮询 /api/v1/accounts/relogin 等端点。

事件类型：
- account.created        账号导入成功
- qr.confirmed          扫码确认登录
- account.cookie_expired  cookie 过期
- account.relogin_needed  需要重新登录
- account.circuit_broken 熔断
- account.status_changed  任何状态变化

P0-8: 失败事件写 DLQ (data/webhook_dlq.jsonl),启动时先重放; 指数退避重试 ≤3 次
"""

from __future__ import annotations
import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from pathlib import Path
from typing import Any
from datetime import datetime, timezone

from app.config import settings

logger = logging.getLogger("collector.webhook")

DLQ_PATH = Path(settings.DATA_DIR) / "webhook_dlq.jsonl"
MAX_RETRIES = 3


def _enqueue_dlq(payload: dict, last_error: str):
    """把失败事件追加到 DLQ 文件 (append-only, jsonl)"""
    try:
        DLQ_PATH.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "payload": payload,
            "attempts": 0,
            "last_error": last_error,
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        }
        with DLQ_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error("DLQ 写入失败: %s", e)


def _read_dlq() -> list[dict]:
    """读 DLQ 所有未完成事件"""
    if not DLQ_PATH.exists():
        return []
    records = []
    try:
        with DLQ_PATH.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except Exception as e:
        logger.error("DLQ 读失败: %s", e)
    return records


def _truncate_dlq():
    """重放完成后清空 DLQ"""
    try:
        if DLQ_PATH.exists():
            DLQ_PATH.unlink()
    except Exception as e:
        logger.warning("DLQ 清空失败: %s", e)


# 全局单例
class WebhookDispatcher:
    def __init__(self):
        self._queue: asyncio.Queue | None = None
        self._worker: asyncio.Task | None = None
        self._secret: str = ""  # HMAC 签名密钥 (从 env 读)

    async def start(self):
        if self._worker is not None:
            return
        # 从 ALERT_WEBHOOK_URL 读 (复用现有配置,确保不被忽略)
        self._queue = asyncio.Queue()
        # 从环境读 secret
        self._secret = os.environ.get("WEBHOOK_SECRET", "")

        # P0-8: 启动时先重放 DLQ (将历史失败事件重新入队)
        replayed = 0
        for rec in _read_dlq():
            payload = rec.get("payload")
            if payload:
                try:
                    self._queue.put_nowait(payload)
                    replayed += 1
                except asyncio.QueueFull:
                    break
        if replayed:
            logger.info("Webhook 启动重放 DLQ: %d 条", replayed)
            # 重放后清空 (新的失败会重新写)
            _truncate_dlq()

        self._worker = asyncio.create_task(self._worker_loop(), name="webhook-dispatcher")
        logger.info("Webhook 派发器已启动")

    async def stop(self):
        if self._worker:
            self._worker.cancel()
            try: await self._worker
            except asyncio.CancelledError: pass
            self._worker = None
        self._queue = None
        logger.info("Webhook 派发器已停止")

    async def notify(self, event: str, account_id: str, platform: str, **extra):
        """添加事件到队列 (非阻塞)"""
        if self._queue is None:
            return
        payload = {
            "event": event,
            "account_id": account_id,
            "platform": platform,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **extra,
        }
        try:
            self._queue.put_nowait(payload)
        except asyncio.QueueFull:
            # P0-8: 队列满时也写 DLQ,确保不丢事件
            logger.warning("Webhook 队列已满,转 DLQ: %s", event)
            _enqueue_dlq(payload, "queue_full")

    async def _worker_loop(self):
        """后台任务: 异步消费队列,推送到 ALERT_WEBHOOK_URL"""
        import httpx

        # 启动时从环境变量读 (env 优先级高于 settings 默认值)
        url = os.environ.get("ALERT_WEBHOOK_URL", "").strip() or settings.ALERT_WEBHOOK_URL
        env_secret = os.environ.get("WEBHOOK_SECRET", "").strip()
        if env_secret:
            self._secret = env_secret

        if not url:
            logger.info("未配置 ALERT_WEBHOOK_URL,Webhook 派发器仅消费队列 (无发送)")
            while True:
                item = await self._queue.get()
                logger.debug("Webhook (无 URL): %s", item)
        else:
            # 显式禁用系统代理 (避免 ALL_PROXY 干扰)
            client = httpx.AsyncClient(timeout=5, trust_env=False)
            logger.info("Webhook 派发器已启动, 目标: %s, secret=已配置" if self._secret else "目标: %s (无签名)", url)
            try:
                while True:
                    item = await self._queue.get()
                    await self._send_with_retry(client, url, item)
            except asyncio.CancelledError:
                raise
            finally:
                await client.aclose()

    async def _send_with_retry(self, client, url: str, payload: dict):
        """P0-8: 指数退避重试,失败写 DLQ"""
        last_err = ""
        for attempt in range(MAX_RETRIES):
            try:
                body = json.dumps(payload, ensure_ascii=False).encode()
                headers = {"Content-Type": "application/json"}
                if self._secret:
                    sig = hmac.new(self._secret.encode(), body, hashlib.sha256).hexdigest()
                    headers["X-Webhook-Signature"] = f"sha256={sig}"
                resp = await client.post(url, content=body, headers=headers)
                if resp.status_code < 400:
                    return
                last_err = f"HTTP {resp.status_code}"
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
            if attempt < MAX_RETRIES - 1:
                # 指数退避 0.5s, 1s, 2s
                await asyncio.sleep(0.5 * (2 ** attempt))
        # 全部失败: 写 DLQ (启动时重放)
        logger.warning("Webhook 失败 %d 次,写 DLQ: %s -- %s",
                       MAX_RETRIES, payload.get("event"), last_err)
        _enqueue_dlq(payload, last_err)


_dispatcher: WebhookDispatcher | None = None


def get_dispatcher() -> WebhookDispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = WebhookDispatcher()
    return _dispatcher


async def start_webhook_dispatcher():
    """在 lifespan 中启动"""
    await get_dispatcher().start()


async def stop_webhook_dispatcher():
    """在 lifespan shutdown 中停止"""
    if _dispatcher:
        await _dispatcher.stop()
