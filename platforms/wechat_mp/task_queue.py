"""微信公众号按作者采集持久化队列。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import uuid
from typing import Any, Callable

from app.core.store import SqliteStore

logger = logging.getLogger("collector.wechat_mp.queue")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _normalize(value: str) -> str:
    return "".join(str(value).lower().split())


class WechatMpTaskRepository:
    def __init__(self, db_name: str = "wechat_mp_tasks.db"):
        self._store = SqliteStore(db_name)
        with self._store.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS wechat_mp_tasks (
                    task_id TEXT PRIMARY KEY,
                    account_name TEXT NOT NULL,
                    dedupe_key TEXT NOT NULL,
                    limit_count INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    result TEXT NOT NULL DEFAULT '{}',
                    error TEXT NOT NULL DEFAULT '',
                    next_attempt_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_wechat_mp_tasks_status
                ON wechat_mp_tasks(status, next_attempt_at, created_at);
            """)
            connection.commit()

    def enqueue(self, account_name: str, limit: int) -> tuple[dict, bool]:
        name = str(account_name).strip()
        dedupe_key = _normalize(name)
        if not dedupe_key:
            raise ValueError("公众号名称不能为空")
        with self._store.connect() as connection:
            row = connection.execute(
                """SELECT * FROM wechat_mp_tasks
                   WHERE dedupe_key=? AND status IN ('pending','running','delayed')
                   ORDER BY created_at LIMIT 1""",
                (dedupe_key,),
            ).fetchone()
            if row:
                return dict(row), False
            task_id = f"wmp_{uuid.uuid4().hex[:16]}"
            now = _now()
            connection.execute(
                """INSERT INTO wechat_mp_tasks
                   (task_id, account_name, dedupe_key, limit_count, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'pending', ?, ?)""",
                (task_id, name, dedupe_key, int(limit), now, now),
            )
            connection.commit()
        return self.get(task_id) or {}, True

    def get(self, task_id: str) -> dict | None:
        row = self._store.fetchone(
            "SELECT * FROM wechat_mp_tasks WHERE task_id=?", (task_id,),
        )
        return dict(row) if row else None

    def list_all(self) -> list[dict]:
        rows = self._store.fetchall(
            "SELECT * FROM wechat_mp_tasks ORDER BY created_at, task_id"
        )
        return [dict(row) for row in rows]

    def claim_next(self) -> dict | None:
        now = _now()
        with self._store.connect() as connection:
            row = connection.execute(
                """SELECT * FROM wechat_mp_tasks
                   WHERE status='pending' OR (status='delayed' AND next_attempt_at<=?)
                   ORDER BY created_at, task_id LIMIT 1""",
                (now,),
            ).fetchone()
            if not row:
                return None
            connection.execute(
                "UPDATE wechat_mp_tasks SET status='running', updated_at=? WHERE task_id=?",
                (now, row["task_id"]),
            )
            connection.commit()
        return self.get(row["task_id"])

    def complete(self, task_id: str, result: dict[str, Any]) -> None:
        self._update(task_id, "completed", json.dumps(result, ensure_ascii=False), "", "")

    def fail(self, task_id: str, error: str) -> None:
        self._update(task_id, "failed", "{}", str(error), "")

    def delay(self, task_id: str, error: str, seconds: int = 300) -> None:
        next_at = datetime.now(timezone.utc) + timedelta(seconds=max(int(seconds), 1))
        self._update(
            task_id,
            "delayed",
            "{}",
            str(error),
            next_at.strftime("%Y-%m-%d %H:%M:%S"),
        )

    def _update(self, task_id: str, status: str, result: str, error: str, next_at: str) -> None:
        with self._store.connect() as connection:
            connection.execute(
                """UPDATE wechat_mp_tasks
                   SET status=?, result=?, error=?, next_attempt_at=?, updated_at=?
                   WHERE task_id=?""",
                (status, result, error, next_at, _now(), task_id),
            )
            connection.commit()

    def recover_interrupted(self) -> int:
        with self._store.connect() as connection:
            cursor = connection.execute(
                "UPDATE wechat_mp_tasks SET status='pending', updated_at=? WHERE status='running'",
                (_now(),),
            )
            connection.commit()
            return cursor.rowcount


class WechatMpTaskWorker:
    def __init__(self, repository: WechatMpTaskRepository | None = None):
        self.repository = repository or WechatMpTaskRepository()
        self._running = False
        self._task: asyncio.Task | None = None
        self._handler: Callable[[str, int], dict] | None = None

    async def start(self, handler: Callable[[str, int], dict]) -> None:
        if self._running:
            return
        self._handler = handler
        self.repository.recover_interrupted()
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="wechat-mp-task-worker")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while self._running:
            task = self.repository.claim_next()
            if not task:
                await asyncio.sleep(1)
                continue
            try:
                result = await asyncio.to_thread(
                    self._handler, task["account_name"], task["limit_count"]
                )
                self.repository.complete(task["task_id"], result)
                try:
                    from .author_subscriptions import get_author_repository
                    repository = get_author_repository()
                    failed = int(result.get("failed", 0) or 0)
                    if failed:
                        repository.mark_failure(
                            task["account_name"],
                            f"正文采集失败{failed}篇",
                        )
                    else:
                        repository.mark_success(
                            task["account_name"], int(result.get("collected", 0) or 0)
                        )
                except Exception as status_exc:
                    logger.warning("公众号作者成功状态回写失败：%s", status_exc)
            except Exception as exc:
                message = str(exc)
                if "账号池暂时不可用" in message or "等待冷却" in message:
                    self.repository.delay(task["task_id"], message)
                else:
                    self.repository.fail(task["task_id"], message)
                try:
                    from .author_subscriptions import get_author_repository
                    get_author_repository().mark_failure(task["account_name"], message)
                except Exception as status_exc:
                    logger.warning("公众号作者失败状态回写失败：%s", status_exc)
                logger.warning("公众号任务 %s 执行失败：%s", task["task_id"], exc)


_worker = WechatMpTaskWorker()


def get_task_worker() -> WechatMpTaskWorker:
    return _worker
