from __future__ import annotations
import json
import sqlite3
import sys
from pathlib import Path
from threading import Lock
from typing import Any
from contextlib import contextmanager
from app.config import DATA_DIR

# Windows 兼容: fcntl 仅 Unix 可用,Windows 用 msvcrt 替代
if sys.platform == "win32":
    import msvcrt
    def _lock_file(f, exclusive: bool = False):
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
    def _unlock_file(f):
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl
    def _lock_file(f, exclusive: bool = False):
        flag = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(f, flag)
    def _unlock_file(f):
        fcntl.flock(f, fcntl.LOCK_UN)


class JsonStore:
    """线程安全+进程安全的JSON文件存储(文件锁+原子写入)"""

    def __init__(self, filename: str):
        self._path = DATA_DIR / filename
        self._lock = Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        with open(self._path, "r", encoding="utf-8") as f:
            _lock_file(f, exclusive=False)
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {}
            finally:
                _unlock_file(f)

    def _write(self, data: dict[str, Any]):
        tmp = self._path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            _lock_file(f, exclusive=True)
            try:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                tmp.rename(self._path)
            finally:
                _unlock_file(f)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._read().get(key, default)

    def set(self, key: str, value: Any):
        with self._lock:
            data = self._read()
            data[key] = value
            self._write(data)

    def delete(self, key: str) -> bool:
        with self._lock:
            data = self._read()
            if key in data:
                del data[key]
                self._write(data)
                return True
            return False

    def all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._read())

    def update(self, key: str, **fields: Any) -> bool:
        with self._lock:
            data = self._read()
            if key not in data or not isinstance(data[key], dict):
                return False
            data[key].update(fields)
            self._write(data)
            return True


class SqliteStore:
    """SQLite 数据库连接管理器 (P1-10: 长连接 + WAL + busy_timeout)

    长连接避免每次 open/close 磁盘开销, WAL 模式允许并发读写,
    busy_timeout 减少 SQLITE_BUSY 错误。
    """

    def __init__(self, db_name: str):
        self._path = DATA_DIR / db_name
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn_lock = Lock()
        self._conn: sqlite3.Connection | None = None
        # 配置 PRAGMA
        try:
            with self._conn_lock:
                conn = self._get_conn()
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("PRAGMA foreign_keys=ON")
        except Exception as e:
            import logging
            logging.getLogger("collector.store").warning("SQLite PRAGMA 初始化失败: %s", e)

    def _get_conn(self) -> sqlite3.Connection:
        """获取 (或创建) 长连接"""
        if self._conn is None:
            self._conn = sqlite3.connect(
                str(self._path),
                check_same_thread=False,  # 多线程共享,靠 lock 串行
                timeout=10.0,
            )
            self._conn.row_factory = sqlite3.Row
        return self._conn

    @contextmanager
    def connect(self):
        with self._conn_lock:
            conn = self._get_conn()
            try:
                yield conn
            except Exception:
                try: conn.rollback()
                except: pass
                raise

    @contextmanager
    def transaction(self):
        with self.connect() as conn:
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def execute(self, sql: str, params: tuple = ()):
        with self.connect() as conn:
            return conn.execute(sql, params)

    def fetchone(self, sql: str, params: tuple = ()):
        with self.connect() as conn:
            return conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: tuple = ()):
        with self.connect() as conn:
            return conn.execute(sql, params).fetchall()
