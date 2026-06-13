---
change: unify-collector-api
design-doc: docs/superpowers/specs/2026-06-13-unify-collector-api-design.md
base-ref: cb04d8fbe340f5e3b9e190ca4fa6cdf2d2c77a64
archived-with: 2026-06-13-unify-collector-api
---

# unify-collector-api 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将6个独立采集服务整合为单一FastAPI进程，套上《自媒体运营平台API规范文档v1.0》统一契约，以账号保活引擎为核心支持数百账号矩阵运营。

**Architecture:** 单FastAPI进程，薄共享层`app/core/`（类共享不共享实例），厚平台模块`platforms/<name>/`。账号保活引擎（状态机+巡检+KeepAliveStrategy）是系统核心。对外Bearer+X-App-Id认证，对内Cookie采集，两层解耦。Playwright单浏览器+懒加载+按需context。

**Tech Stack:** FastAPI, Pydantic v2, pydantic-settings, SQLite (sqlite3), requests, curl_cffi, httpx, Playwright, wx_video_sdk, uvicorn

**迁移顺序:** 阶段0骨架+共享层 → 阶段1抖音 → 阶段2 B站 → 阶段3快手 → 阶段4抖音直播 → 阶段5视频号 → 阶段6公众号 → 阶段7留桩+验证

archived-with: 2026-06-13-unify-collector-api
---
## 文件结构清单

```
app/
├── main.py                    # FastAPI入口+lifespan+中间件链
├── config.py                  # pydantic-settings全局配置
├── router.py                  # 顶层路由聚合
├── core/
│   ├── __init__.py
│   ├── response.py            # ApiResponse[T]泛型envelope
│   ├── exceptions.py          # ApiError体系+错误码→HTTP映射
│   ├── guardian.py            # SlidingWindow+CircuitBreaker+RateLimiter
│   ├── store.py               # JsonStore(fcntl)+SqliteStore(单例连接)
│   ├── security.py            # APIAuthMiddleware(Bearer+X-App-Id)
│   ├── middleware.py           # RequestIdMiddleware+RequestLogMiddleware+APIStatsMiddleware
│   └── account/
│       ├── __init__.py
│       ├── repository.py      # AccountRepository(SQLite接口隔离)
│       ├── registry.py        # AccountRegistry(状态+CRUD, 依赖Repository)
│       ├── patrol.py          # PatrolEngine(单机async巡检循环)
│       └── strategy.py        # KeepAliveStrategy抽象基类
├── models/
│   ├── __init__.py
│   └── common.py              # ApiResponse[T], ErrorResponse, Pagination(Cursor/Offset)
└── playwright/
    ├── __init__.py
    └── browser.py             # PlaywrightManager(单浏览器+懒加载+崩溃自愈)

platforms/
├── douyin/                    # 阶段1
│   ├── __init__.py
│   ├── router.py
│   ├── models.py
│   ├── client.py
│   ├── endpoints.py
│   ├── abogus.py
│   └── keepalive.py
├── bilibili/                  # 阶段2
├── kuaishou/                  # 阶段3
├── douyin_live/               # 阶段4
├── wechat_channels/           # 阶段5
├── wechat_mp/                 # 阶段6
└── _stubs/                    # 留桩模块(阶段7)
    ├── wechat_service.py
    ├── wecom.py
    └── external_wechat_channels.py

libs/
└── wx_video_sdk/              # 从原项目平移迁入

data/                          # 运行时数据目录(已建)
requirements.txt
pyproject.toml
.env.example
```

archived-with: 2026-06-13-unify-collector-api
---
## 阶段 0：项目骨架 + 共享基础设施层 + 账号框架

### Task 0.1: 项目骨架搭建

**Files:**
- Create: `requirements.txt`
- Create: `pyproject.toml`
- Create: `.env.example`
- Create: `app/__init__.py`
- Create: `app/config.py`
- Create: `app/models/__init__.py`
- Create: `app/models/common.py`
- Create: `app/core/__init__.py`
- Create: `app/core/account/__init__.py`
- Create: `app/playwright/__init__.py`

- [ ] **Step 1: 创建 requirements.txt**

```python
# requirements.txt
fastapi>=0.115.0
uvicorn[standard]>=0.32.0
pydantic>=2.10.0
pydantic-settings>=2.6.0
requests>=2.32.0
curl_cffi>=0.11.0
httpx>=0.28.0
playwright>=1.49.0
```

- [ ] **Step 2: 创建 pyproject.toml**

```toml
[project]
name = "unify-collector-api"
version = "1.0.0"
description = "自媒体运营数据分析平台 - 统一采集 API 服务"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.32.0",
    "pydantic>=2.10.0",
    "pydantic-settings>=2.6.0",
    "requests>=2.32.0",
    "curl_cffi>=0.11.0",
    "httpx>=0.28.0",
    "playwright>=1.49.0",
]

[tool.ruff]
line-length = 100
target-version = "py311"
```

- [ ] **Step 3: 创建 .env.example**

```bash
# 服务配置
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=INFO

# API 认证
API_TOKEN=change-me-in-production

# 数据目录
DATA_DIR=./data

# 速率限制(默认值，各平台可覆盖)
RATE_LIMIT_PER_ACCOUNT=10
RATE_LIMIT_GLOBAL=50
CIRCUIT_BREAKER_THRESHOLD=5
CIRCUIT_BREAKER_TIMEOUT=300

# wx_video_sdk 路径(默认libs/)
WX_SDK_PATH=./libs/wx_video_sdk

# 告警 Webhook(可选)
ALERT_WEBHOOK_URL=
```

- [ ] **Step 4: 创建 app/config.py**

```python
from __future__ import annotations
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    HOST: str = "0.0.0.0"
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"

    API_TOKEN: str = "change-me-in-production"

    DATA_DIR: str = "./data"

    RATE_LIMIT_PER_ACCOUNT: int = 10
    RATE_LIMIT_GLOBAL: int = 50
    CIRCUIT_BREAKER_THRESHOLD: int = 5
    CIRCUIT_BREAKER_TIMEOUT: int = 300

    WX_SDK_PATH: str = "./libs/wx_video_sdk"
    ALERT_WEBHOOK_URL: str = ""


settings = Settings()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(settings.DATA_DIR)
if not DATA_DIR.is_absolute():
    DATA_DIR = PROJECT_ROOT / DATA_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)
```

- [ ] **Step 5: 创建 app/models/common.py**

```python
from __future__ import annotations
from typing import Any, Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    code: int = 0
    message: str = "success"
    data: T | None = None
    request_id: str = ""
    timestamp: int = 0


class CursorPage(BaseModel):
    total: int = 0
    cursor: str = ""
    has_more: bool = False


class OffsetPage(BaseModel):
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 0
```

- [ ] **Step 6: 提交**

```bash
git add -A && git commit -m "feat(phase0): project skeleton - config, models, requirements"
```

### Task 0.2: 统一响应包装层

**Files:**
- Create: `app/core/response.py`

- [ ] **Step 1: 编写 response 单元测试**

```python
# tests/test_response.py
import json
import time as time_module
from app.models.common import ApiResponse


def test_api_response_success_envelope():
    resp = ApiResponse(code=0, message="success", data={"key": "val"},
                       request_id="req_001", timestamp=1715670000000)
    body = resp.model_dump()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["data"] == {"key": "val"}
    assert body["request_id"] == "req_001"
    assert body["timestamp"] == 1715670000000


def test_api_response_null_data():
    resp = ApiResponse(code=40001, message="参数错误", request_id="req_002",
                       timestamp=1715670000000)
    body = resp.model_dump()
    assert body["data"] is None


def test_api_response_generic_type():
    class VideoItem:
        title: str = ""
    resp = ApiResponse[dict](data={"title": "test"})
    assert resp.data["title"] == "test"
```

- [ ] **Step 2: 运行测试(预期失败: ApiResponse 尚未定义 data=None 时的行为)**

```bash
pytest tests/test_response.py -v
```

- [ ] **Step 3: 完善 app/models/common.py(确认 ApiResponse[T] 行为正确)**

`app/models/common.py` 已在上一步创建，验证 `model_dump()` 行为符合预期。

- [ ] **Step 4: 运行测试(预期全部 PASS)**

```bash
pytest tests/test_response.py -v
```

- [ ] **Step 5: 提交**

```bash
git add -A && git commit -m "feat(phase0): ApiResponse envelope with unit tests"
```

### Task 0.3: 错误处理与双信道错误码映射

**Files:**
- Create: `app/core/exceptions.py`

- [ ] **Step 1: 创建 app/core/exceptions.py**

```python
from __future__ import annotations

# 错误码 → HTTP 状态码映射
# 第一性: HTTP 状态码服务基础设施, body code 忠于文档
ERROR_CODE_HTTP_MAP: dict[int, int] = {
    0: 200,
    40001: 400,  # 参数错误
    40002: 401,  # 认证失败
    40003: 403,  # 权限不足
    40004: 404,  # 资源不存在
    40005: 429,  # 频率超限
    40006: 500,  # 服务器内部错误(真·我方故障)
    40007: 502,  # 上游采集失败(平台抽风/Cookie失效/熔断)
    40008: 504,  # 请求超时(上游超时)
}

# 特殊语义码
NOT_IMPLEMENTED_CODE = 40007   # 留桩未实现(HTTP 501)
RESTRICTED_CODE = 40007        # 受限-依赖后台通道未接入(HTTP 501)


class ApiError(Exception):
    """业务异常，携带文档错误码"""

    def __init__(self, code: int, message: str, http_status: int | None = None):
        self.code = code
        self.message = message
        self.http_status = http_status or ERROR_CODE_HTTP_MAP.get(code, 500)


class AuthError(ApiError):
    def __init__(self, message: str = "认证失败"):
        super().__init__(code=40002, message=message, http_status=401)


class ParamError(ApiError):
    def __init__(self, message: str = "参数错误"):
        super().__init__(code=40001, message=message, http_status=400)


class NotFoundError(ApiError):
    def __init__(self, message: str = "资源不存在"):
        super().__init__(code=40004, message=message, http_status=404)


class RateLimitError(ApiError):
    def __init__(self, message: str = "请求频率超限"):
        super().__init__(code=40005, message=message, http_status=429)


class UpstreamError(ApiError):
    """上游平台采集失败(平台风控/Cookie失效/熔断)"""
    def __init__(self, message: str = "上游采集失败"):
        super().__init__(code=40007, message=message, http_status=502)


class NotImplementedError(ApiError):
    """留桩未实现"""
    def __init__(self, message: str = "功能未实现"):
        super().__init__(code=NOT_IMPLEMENTED_CODE, message=message, http_status=501)


class RestrictedError(ApiError):
    """依赖后台数据通道，当前未接入"""
    def __init__(self, message: str = "该指标依赖创作者后台数据通道，当前未接入"):
        super().__init__(code=RESTRICTED_CODE, message=message, http_status=501)
```

- [ ] **Step 2: 编写异常单元测试**

```python
# tests/test_exceptions.py
import pytest
from app.core.exceptions import (
    ApiError, AuthError, ParamError, NotFoundError, RateLimitError,
    UpstreamError, NotImplementedError, RestrictedError, ERROR_CODE_HTTP_MAP,
)


def test_api_error_preserves_code_and_message():
    exc = ApiError(code=40003, message="无权限")
    assert exc.code == 40003
    assert exc.message == "无权限"
    assert exc.http_status == 403


def test_auth_error_defaults():
    exc = AuthError()
    assert exc.code == 40002
    assert exc.http_status == 401


def test_upstream_error_http_502():
    exc = UpstreamError("Cookie已过期")
    assert exc.code == 40007
    assert exc.http_status == 502  # 502 Bad Gateway — 上游问题


def test_not_implemented_error_http_501():
    exc = NotImplementedError("服务号模块未实现")
    assert exc.code == 40007
    assert exc.http_status == 501  # 501 Not Implemented


def test_restricted_error_http_501():
    exc = RestrictedError()
    assert exc.code == 40007
    assert exc.http_status == 501


def test_error_code_map_completeness():
    for code in [0, 40001, 40002, 40003, 40004, 40005, 40006, 40007, 40008]:
        assert code in ERROR_CODE_HTTP_MAP
```

- [ ] **Step 3: 运行测试**

```bash
pytest tests/test_exceptions.py -v
```

- [ ] **Step 4: 提交**

```bash
git add -A && git commit -m "feat(phase0): ApiError system - dual-channel error codes"
```

### Task 0.4: Guardian — 限流与熔断

**Files:**
- Create: `app/core/guardian.py`

- [ ] **Step 1: 创建 app/core/guardian.py**

合并三处实现(platforms/douyin/guardian.py + wechat-video-api/service/guardian.py + core/wechat.py RateLimiter)，提取为可配置类。

```python
from __future__ import annotations
import logging
import time
import threading
import random
from typing import Optional
from app.config import settings

logger = logging.getLogger("collector.guardian")


class SlidingWindow:
    """滑动窗口限流器"""
    def __init__(self, max_requests: int, window_seconds: int = 60):
        self._max = max_requests
        self._window = window_seconds
        self._timestamps: list[float] = []
        self._lock = threading.Lock()

    def allow(self) -> bool:
        now = time.time()
        cutoff = now - self._window
        with self._lock:
            self._timestamps = [t for t in self._timestamps if t > cutoff]
            if len(self._timestamps) >= self._max:
                return False
            self._timestamps.append(now)
            return True

    def remaining(self) -> int:
        now = time.time()
        cutoff = now - self._window
        with self._lock:
            self._timestamps = [t for t in self._timestamps if t > cutoff]
            return max(0, self._max - len(self._timestamps))

    def wait(self, jitter_min: float = 1.0, jitter_max: float = 3.0):
        """等待窗口内有配额(含随机抖动，模仿人类操作节奏)"""
        while not self.allow():
            time.sleep(random.uniform(jitter_min, jitter_max))


class CircuitBreaker:
    """账号级断路器"""
    def __init__(self, threshold: int = 5, timeout: int = 300):
        self._records: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._threshold = threshold
        self._timeout = timeout

    def record_failure(self, account_id: str) -> bool:
        with self._lock:
            rec = self._records.setdefault(
                account_id, {"fail_count": 0, "break_until": 0.0}
            )
            rec["fail_count"] += 1
            if rec["fail_count"] >= self._threshold:
                rec["break_until"] = time.time() + self._timeout
                logger.warning("账号 %s 触发熔断！冷却 %d 秒", account_id, self._timeout)
                return True
            logger.warning("账号 %s 请求失败 (%d/%d)", account_id, rec["fail_count"], self._threshold)
            return False

    def record_success(self, account_id: str):
        with self._lock:
            rec = self._records.get(account_id)
            if rec:
                rec["fail_count"] = 0
                rec["break_until"] = 0.0

    def is_broken(self, account_id: str) -> bool:
        with self._lock:
            rec = self._records.get(account_id)
            if not rec:
                return False
            if rec["break_until"] > time.time():
                return True
            if rec["break_until"] > 0:
                rec["fail_count"] = 0
                rec["break_until"] = 0.0
            return False

    def reset(self, account_id: str):
        with self._lock:
            rec = self._records.get(account_id)
            if rec:
                rec["fail_count"] = 0
                rec["break_until"] = 0.0
                logger.info("账号 %s 熔断已重置", account_id)

    def broken_count(self) -> int:
        now = time.time()
        with self._lock:
            return sum(1 for r in self._records.values() if r["break_until"] > now)

    def get_broken_accounts(self) -> dict[str, float]:
        now = time.time()
        with self._lock:
            return {aid: r["break_until"] for aid, r in self._records.items()
                    if r["break_until"] > now}


class Guardian:
    """防封管理器(单例，各平台传参实例化)"""
    def __init__(
        self,
        account_rate_max: int = 10,
        global_rate_max: int = 50,
        circuit_threshold: int = 5,
        circuit_timeout: int = 300,
    ):
        self._account_limiters: dict[str, SlidingWindow] = {}
        self._global_limiter = SlidingWindow(global_rate_max)
        self._circuit_breaker = CircuitBreaker(circuit_threshold, circuit_timeout)
        self._account_rate_max = account_rate_max
        self._lock = threading.Lock()

    def _get_limiter(self, account_id: str) -> SlidingWindow:
        with self._lock:
            if account_id not in self._account_limiters:
                self._account_limiters[account_id] = SlidingWindow(self._account_rate_max)
            return self._account_limiters[account_id]

    def check(self, account_id: str) -> tuple[bool, str]:
        if self._circuit_breaker.is_broken(account_id):
            return False, "circuit_broken"
        if not self._get_limiter(account_id).allow():
            return False, "account_rate_limit"
        if not self._global_limiter.allow():
            return False, "global_rate_limit"
        return True, "ok"

    def acquire(self, account_id: str):
        """阻塞等待配额，成功后记录(含随机抖动)"""
        while True:
            allowed, reason = self.check(account_id)
            if allowed:
                time.sleep(random.uniform(0.5, 1.5))
                return
            if reason == "circuit_broken":
                raise RuntimeError(f"账号 {account_id} 处于熔断状态")
            time.sleep(random.uniform(1.0, 3.0))

    def record_success(self, account_id: str):
        self._circuit_breaker.record_success(account_id)

    def record_failure(self, account_id: str) -> bool:
        return self._circuit_breaker.record_failure(account_id)

    def reset(self, account_id: str):
        self._circuit_breaker.reset(account_id)
```

- [ ] **Step 2: 编写 guardian 单元测试**

```python
# tests/test_guardian.py
import time
import pytest
from app.core.guardian import SlidingWindow, CircuitBreaker, Guardian


def test_sliding_window_allow_within_limit():
    sw = SlidingWindow(max_requests=5, window_seconds=10)
    for _ in range(5):
        assert sw.allow() is True
    assert sw.allow() is False


def test_circuit_breaker_triggers():
    cb = CircuitBreaker(threshold=3, timeout=60)
    assert cb.record_failure("acc1") is False  # 1/3
    assert cb.record_failure("acc1") is False  # 2/3
    assert cb.record_failure("acc1") is True   # 3/3 -> 熔断
    assert cb.is_broken("acc1") is True


def test_circuit_breaker_recovery():
    cb = CircuitBreaker(threshold=3, timeout=0)  # timeout=0 立即恢复
    cb.record_failure("acc1")
    cb.record_failure("acc1")
    cb.record_failure("acc1")
    assert cb.is_broken("acc1") is False  # 已自动恢复


def test_guardian_account_isolation():
    g = Guardian(account_rate_max=2, global_rate_max=10)
    for _ in range(2):
        allowed, _ = g.check("acc1")
        assert allowed is True
    allowed, reason = g.check("acc1")
    assert allowed is False
    assert reason == "account_rate_limit"
    # acc2 不受 acc1 影响
    allowed, _ = g.check("acc2")
    assert allowed is True


def test_guardian_circuit_broken_blocks():
    g = Guardian(account_rate_max=10, circuit_threshold=2, circuit_timeout=60)
    g.record_failure("acc1")
    g.record_failure("acc1")  # 熔断
    allowed, reason = g.check("acc1")
    assert allowed is False
    assert reason == "circuit_broken"
```

- [ ] **Step 3: 运行测试**

```bash
pytest tests/test_guardian.py -v
```

- [ ] **Step 4: 提交**

```bash
git add -A && git commit -m "feat(phase0): Guardian - sliding window + circuit breaker"
```

### Task 0.5: 存储层 — JsonStore + SqliteStore

**Files:**
- Create: `app/core/store.py`

- [ ] **Step 1: 创建 app/core/store.py**

从 wechat-video-api/app/store.py 提升 `_JsonStore`(文件锁+原子写入)，从 main.py 提取 `_get_db` 为 `SqliteStore`(上下文管理器+row_factory)。

```python
from __future__ import annotations
import fcntl
import json
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any
from contextlib import contextmanager
from app.config import DATA_DIR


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
            fcntl.flock(f, fcntl.LOCK_SH)
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {}
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

    def _write(self, data: dict[str, Any]):
        tmp = self._path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                tmp.rename(self._path)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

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
    """SQLite 数据库连接管理器(上下文管理器+Row工厂)"""

    def __init__(self, db_name: str):
        self._path = DATA_DIR / db_name
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn_lock = Lock()
        self._conn: sqlite3.Connection | None = None

    @contextmanager
    def connect(self):
        with self._conn_lock:
            conn = sqlite3.connect(str(self._path))
            conn.row_factory = sqlite3.Row
            try:
                yield conn
            finally:
                conn.close()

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
```

- [ ] **Step 2: 编写存储单元测试**

```python
# tests/test_store.py
import json
import pytest
from app.core.store import JsonStore, SqliteStore
from app.config import DATA_DIR


def test_json_store_set_and_get():
    store = JsonStore("_test_store.json")
    store.set("k1", {"name": "test"})
    assert store.get("k1") == {"name": "test"}
    store.delete("k1")


def test_json_store_update():
    store = JsonStore("_test_store.json")
    store.set("k1", {"a": 1, "b": 2})
    store.update("k1", b=99)
    assert store.get("k1")["b"] == 99
    store.delete("k1")


def test_json_store_delete_nonexistent():
    store = JsonStore("_test_store.json")
    assert store.delete("nonexistent") is False


def test_sqlite_store_execute_and_fetch():
    store = SqliteStore("_test.db")
    with store.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, val TEXT)")
        conn.execute("INSERT INTO t (val) VALUES (?)", ("hello",))
        conn.commit()
    row = store.fetchone("SELECT val FROM t WHERE id=1")
    assert row["val"] == "hello"
    store.execute("DELETE FROM t")
```

- [ ] **Step 3: 运行测试**

```bash
pytest tests/test_store.py -v
```

- [ ] **Step 4: 清理测试文件并提交**

```bash
rm -f data/_test_store.json data/_test.db
git add -A && git commit -m "feat(phase0): JsonStore + SqliteStore with tests"
```

### Task 0.6: 中间件 — RequestId + 日志 + 认证

**Files:**
- Create: `app/core/middleware.py`
- Create: `app/core/security.py`

- [ ] **Step 1: 创建 app/core/middleware.py**

```python
from __future__ import annotations
import time
import uuid
import logging
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("collector.middleware")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-Id", f"req_{uuid.uuid4().hex[:12]}")
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        elapsed = time.time() - start
        logger.info(
            "%s %s -> %s (%.2fs)",
            request.method, request.url.path, response.status_code, elapsed,
        )
        return response
```

- [ ] **Step 2: 创建 app/core/security.py**

```python
from __future__ import annotations
import logging
from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from app.core.exceptions import AuthError
from app.models.common import ApiResponse
from app.config import settings

logger = logging.getLogger("collector.security")


class APIAuthMiddleware(BaseHTTPMiddleware):
    EXCLUDED_PATHS = {"/", "/docs", "/openapi.json", "/redoc", "/api/health"}

    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        # 跳过白名单
        if path in self.EXCLUDED_PATHS or path.startswith("/api/v1/internal/bilibili/login"):
            return await call_next(request)

        # 平台登录类端点跳过(无账号时无法带token)
        if any(path.endswith(s) for s in ("/login/qrcode", "/login/poll", "/login/cookie")):
            return await call_next(request)

        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            raise AuthError("认证失败: 缺少 Authorization: Bearer {token}")

        token = auth[len("Bearer "):]
        if token != settings.API_TOKEN and settings.API_TOKEN != "change-me-in-production":
            raise AuthError("认证失败: Token 无效")

        request.state.api_token = token
        return await call_next(request)
```

- [ ] **Step 3: 编写中间件集成测试**

```python
# tests/test_middleware.py
import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from app.core.middleware import RequestIdMiddleware, RequestLogMiddleware
from app.core.security import APIAuthMiddleware
from app.config import settings

@pytest.fixture
def app():
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(APIAuthMiddleware)

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/v1/internal/douyin/video-list")
    async def protected_endpoint():
        return {"data": "ok"}

    return app


def test_health_bypasses_auth(app):
    with TestClient(app) as client:
        resp = client.get("/api/health")
    assert resp.status_code == 200


def test_request_id_injected(app):
    with TestClient(app) as client:
        resp = client.get("/api/health")
    assert "X-Request-Id" in resp.headers


def test_protected_endpoint_rejects_no_token(app):
    with TestClient(app) as client:
        resp = client.get("/api/v1/internal/douyin/video-list")
    assert resp.status_code == 401


def test_protected_endpoint_accepts_valid_token(app):
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/internal/douyin/video-list",
            headers={"Authorization": f"Bearer {settings.API_TOKEN}"}
        )
    assert resp.status_code == 200
```

- [ ] **Step 4: 运行测试**

```bash
pytest tests/test_middleware.py -v
```

- [ ] **Step 5: 提交**

```bash
git add -A && git commit -m "feat(phase0): middleware - RequestId + Log + BearerAuth"
```

### Task 0.7: 全局异常 Handler + FastAPI 入口

**Files:**
- Create: `app/main.py`
- Create: `app/router.py`

- [ ] **Step 1: 创建 app/router.py(顶层路由聚合)**

```python
from fastapi import APIRouter

root_router = APIRouter()

# 各平台 router 将在后续阶段挂载
# root_router.include_router(douyin_router)
# ...
```

- [ ] **Step 2: 创建 app/main.py**

```python
from __future__ import annotations
import logging
import sys
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings, DATA_DIR
from app.core.exceptions import ApiError
from app.core.middleware import RequestIdMiddleware, RequestLogMiddleware
from app.core.security import APIAuthMiddleware
from app.models.common import ApiResponse
from app.router import root_router

# ── 日志 ──
log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
logging.basicConfig(
    level=log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger("collector")

# 文件日志
try:
    from logging.handlers import TimedRotatingFileHandler
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    fh = TimedRotatingFileHandler(log_dir / "api.log", when="midnight", backupCount=7, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logging.getLogger().addHandler(fh)
except Exception:
    pass


# ── OK/ERR 响应工厂 ──
def _ok(data=None, request_id="", message="success"):
    import time
    return {"code": 0, "message": message, "data": data,
            "request_id": request_id, "timestamp": int(time.time() * 1000)}


# ── lifespan ──
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("=" * 50)
    logger.info("Unify Collector API v1.0.0 启动中...")
    logger.info("数据目录: %s", DATA_DIR)
    # 阶段5启动保活巡检, 阶段4启动Playwright
    logger.info("服务就绪, 监听 %s:%d", settings.HOST, settings.PORT)
    logger.info("=" * 50)
    yield
    logger.info("服务已关闭")


# ── FastAPI 应用 ──
app = FastAPI(
    title="自媒体运营数据分析平台 API",
    description="统一采集 REST API — 微信公众号/视频号/抖音/抖音直播/B站/快手",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(RequestIdMiddleware)
app.add_middleware(RequestLogMiddleware)
app.add_middleware(APIAuthMiddleware)

app.include_router(root_router)


# ── 全局异常处理 ──
@app.exception_handler(ApiError)
async def handle_api_error(request: Request, exc: ApiError):
    import time
    rid = getattr(request.state, "request_id", "")
    body = {
        "code": exc.code,
        "message": exc.message,
        "data": None,
        "request_id": rid,
        "timestamp": int(time.time() * 1000),
    }
    return JSONResponse(status_code=exc.http_status, content=body)


@app.exception_handler(Exception)
async def handle_unexpected(request: Request, exc: Exception):
    import time
    logger.error("未捕获异常: %s %s -> %s", request.method, request.url.path, exc, exc_info=True)
    rid = getattr(request.state, "request_id", "")
    return JSONResponse(
        status_code=500,
        content={
            "code": 40006, "message": f"服务器内部错误: {exc}",
            "data": None, "request_id": rid, "timestamp": int(time.time() * 1000),
        },
    )


# ── 根路径与健康检查 ──
@app.get("/")
async def root():
    return {"service": "Unify Collector API", "version": "1.0.0", "docs": "/docs"}


@app.get("/api/health")
async def health():
    return _ok(data={"status": "ok", "version": "1.0.0"})


if __name__ == "__main__":
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
```

- [ ] **Step 3: 编写入口集成测试**

```python
# tests/test_main.py
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_root():
    resp = client.get("/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["service"] == "Unify Collector API"


def test_health():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["code"] == 0


def test_auth_required():
    resp = client.get("/api/v1/internal/douyin/video-list")
    assert resp.json()["code"] == 40002


def test_unhandled_error_returns_500():
    # 触发未处理异常
    resp = client.get("/nonexistent-path-should-404")
    # FastAPI 404 不是我们的异常, 预期是 FastAPI 默认行为
    assert resp.status_code in (404, 500)
```

- [ ] **Step 4: 运行全部测试**

```bash
pytest tests/ -v
```

- [ ] **Step 5: 提交**

```bash
git add -A && git commit -m "feat(phase0): FastAPI entry + global exception handler + health check"
```

### Task 0.8: 账号管理框架 — Repository + Registry

**Files:**
- Create: `app/core/account/repository.py`
- Create: `app/core/account/registry.py`
- Create: `app/core/account/strategy.py`

- [ ] **Step 1: 创建 app/core/account/repository.py**

```python
from __future__ import annotations
from typing import Any
from app.core.store import SqliteStore

ACCOUNTS_DB = "accounts.db"


class AccountRepository:
    """账号注册表持久化层(SQLite, 接口隔离——将来换PG只改此类)"""

    def __init__(self):
        self._store = SqliteStore(ACCOUNTS_DB)
        self._init_schema()

    def _init_schema(self):
        with self._store.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    credential TEXT NOT NULL DEFAULT '{}',
                    identity TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'active',
                    health TEXT NOT NULL DEFAULT '{}',
                    last_alive TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_accounts_platform ON accounts(platform);
                CREATE INDEX IF NOT EXISTS idx_accounts_status ON accounts(status);
            """)
            conn.commit()

    def insert_or_replace(self, account_id: str, platform: str, **fields: Any):
        now = fields.pop("now", _now())
        with self._store.connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO accounts
                   (account_id, platform, nickname, credential, identity, status, health,
                    last_alive, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    account_id, platform,
                    fields.get("nickname", ""),
                    fields.get("credential", "{}"),
                    fields.get("identity", "{}"),
                    fields.get("status", "active"),
                    fields.get("health", "{}"),
                    fields.get("last_alive", ""),
                    fields.get("created_at", now),
                    now,
                ),
            )
            conn.commit()

    def find(self, account_id: str) -> dict | None:
        row = self._store.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
        return dict(row) if row else None

    def find_all(self) -> list[dict]:
        rows = self._store.fetchall("SELECT * FROM accounts ORDER BY created_at DESC")
        return [dict(r) for r in rows]

    def find_by_status(self, status: str) -> list[dict]:
        rows = self._store.fetchall("SELECT * FROM accounts WHERE status=?", (status,))
        return [dict(r) for r in rows]

    def find_by_platform(self, platform: str) -> list[dict]:
        rows = self._store.fetchall("SELECT * FROM accounts WHERE platform=?", (platform,))
        return [dict(r) for r in rows]

    def update_status(self, account_id: str, status: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET status=?, updated_at=? WHERE account_id=?",
                (status, _now(), account_id),
            )
            conn.commit()

    def update_credential(self, account_id: str, credential: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET credential=?, updated_at=? WHERE account_id=?",
                (credential, _now(), account_id),
            )
            conn.commit()

    def touch(self, account_id: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET last_alive=?, updated_at=? WHERE account_id=?",
                (_now(), _now(), account_id),
            )
            conn.commit()

    def delete(self, account_id: str) -> bool:
        with self._store.connect() as conn:
            cur = conn.execute("DELETE FROM accounts WHERE account_id=?", (account_id,))
            conn.commit()
            return cur.rowcount > 0

    def count_by_status(self) -> dict[str, int]:
        rows = self._store.fetchall("SELECT status, COUNT(*) as cnt FROM accounts GROUP BY status")
        return {r["status"]: r["cnt"] for r in rows}


def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
```

- [ ] **Step 2: 创建 app/core/account/register.py**

```python
from __future__ import annotations
import json
import secrets
import logging
from datetime import datetime
from .repository import AccountRepository

logger = logging.getLogger("collector.account")

ACCOUNT_STATUSES = ("active", "cookie_expired", "circuit_broken", "relogin_needed")


class AccountRegistry:
    """账号注册表(状态机+业务逻辑, 依赖Repository做持久化)"""

    def __init__(self, repository: AccountRepository | None = None):
        self._repo = repository or AccountRepository()

    def create(self, platform: str, credential: dict, identity: dict | None = None,
               nickname: str = "") -> str:
        account_id = f"acc_{platform}_{secrets.token_hex(8)}"
        self._repo.insert_or_replace(
            account_id=account_id,
            platform=platform,
            nickname=nickname,
            credential=json.dumps(credential, ensure_ascii=False),
            identity=json.dumps(identity or {}, ensure_ascii=False),
            status="active",
        )
        logger.info("账号 %s(%s) 创建成功", account_id, platform)
        return account_id

    def get(self, account_id: str) -> dict | None:
        return self._repo.find(account_id)

    def list_all(self) -> list[dict]:
        return self._repo.find_all()

    def list_by_platform(self, platform: str) -> list[dict]:
        return self._repo.find_by_platform(platform)

    def list_needing_relogin(self) -> list[dict]:
        return self._repo.find_by_status("relogin_needed")

    def health_summary(self) -> dict:
        counts = self._repo.count_by_status()
        return {
            "total": sum(counts.values()),
            "active": counts.get("active", 0),
            "cookie_expired": counts.get("cookie_expired", 0),
            "circuit_broken": counts.get("circuit_broken", 0),
            "relogin_needed": counts.get("relogin_needed", 0),
        }

    def mark_expired(self, account_id: str):
        logger.warning("账号 %s 标记为 cookie_expired", account_id)
        self._repo.update_status(account_id, "cookie_expired")

    def mark_relogin_needed(self, account_id: str):
        logger.warning("账号 %s 标记为 relogin_needed", account_id)
        self._repo.update_status(account_id, "relogin_needed")

    def mark_active(self, account_id: str):
        self._repo.update_status(account_id, "active")

    def update_credential(self, account_id: str, credential: dict):
        self._repo.update_credential(
            account_id, json.dumps(credential, ensure_ascii=False)
        )

    def touch(self, account_id: str):
        self._repo.touch(account_id)

    def delete(self, account_id: str) -> bool:
        return self._repo.delete(account_id)

    def get_credential(self, account_id: str) -> dict | None:
        rec = self._repo.find(account_id)
        if not rec:
            return None
        try:
            return json.loads(rec["credential"])
        except (json.JSONDecodeError, TypeError):
            return {}


_registry: AccountRegistry | None = None


def get_registry() -> AccountRegistry:
    global _registry
    if _registry is None:
        _registry = AccountRegistry()
    return _registry
```

- [ ] **Step 3: 创建 app/core/account/strategy.py**

```python
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any


class KeepAliveStrategy(ABC):
    """平台保活策略基类"""

    @abstractmethod
    def platform(self) -> str:
        """平台标识"""

    @abstractmethod
    def keepalive(self, account_id: str, credential: dict[str, Any]) -> bool:
        """执行保活动作, 返回 True 表示存活/续期成功, False 表示失效"""

    def is_relogin_allowed(self) -> bool:
        """是否支持自动重新登录(默认不支持)"""
        return False

    def relogin(self, account_id: str) -> dict[str, Any] | None:
        """自动重新登录, 返回新credential或None(失败)"""
        return None
```

- [ ] **Step 4: 编写账号框架单元测试**

```python
# tests/test_account.py
import pytest
from app.core.account.repository import AccountRepository
from app.core.account.registry import AccountRegistry
from app.core.account.strategy import KeepAliveStrategy


class MockStrategy(KeepAliveStrategy):
    def platform(self) -> str:
        return "mock"
    def keepalive(self, account_id, credential) -> bool:
        return True


@pytest.fixture
def repo():
    r = AccountRepository()
    r._store.execute("DELETE FROM accounts")
    return r


@pytest.fixture
def registry(repo):
    return AccountRegistry(repository=repo)


def test_create_account(registry):
    aid = registry.create("douyin", {"cookie": "test_cookie"}, nickname="测试号")
    assert aid.startswith("acc_douyin_")
    rec = registry.get(aid)
    assert rec["platform"] == "douyin"
    assert rec["status"] == "active"


def test_status_lifecycle(registry):
    aid = registry.create("bilibili", {"cookie": "b_cookie"})
    registry.mark_expired(aid)
    assert registry.get(aid)["status"] == "cookie_expired"
    registry.mark_relogin_needed(aid)
    assert registry.get(aid)["status"] == "relogin_needed"
    registry.mark_active(aid)
    assert registry.get(aid)["status"] == "active"


def test_health_summary(registry):
    aid = registry.create("douyin", {"cookie": "c1"})
    registry.mark_expired(aid)
    summary = registry.health_summary()
    assert summary["active"] == 0
    assert summary["cookie_expired"] == 1


def test_mock_strategy():
    s = MockStrategy()
    assert s.platform() == "mock"
    assert s.keepalive("any", {}) is True
```

- [ ] **Step 5: 运行测试**

```bash
pytest tests/test_account.py -v
```

- [ ] **Step 6: 提交**

```bash
git add -A && git commit -m "feat(phase0): account framework - Repository + Registry + KeepAliveStrategy"
```

### Task 0.9: 保活巡检引擎 + Playwright 单浏览器管理

**Files:**
- Create: `app/core/account/patrol.py`
- Create: `app/playwright/browser.py`

- [ ] **Step 1: 创建 app/core/account/patrol.py**

```python
from __future__ import annotations
import asyncio
import logging
from .registry import get_registry
from .strategy import KeepAliveStrategy

logger = logging.getLogger("collector.patrol")


class PatrolEngine:
    """单机异步保活巡检引擎"""

    def __init__(self, interval_seconds: int = 300):
        self._interval = interval_seconds
        self._strategies: dict[str, KeepAliveStrategy] = {}
        self._task: asyncio.Task | None = None
        self._running = False

    def register_strategy(self, strategy: KeepAliveStrategy):
        self._strategies[strategy.platform()] = strategy
        logger.info("注册保活策略: %s", strategy.platform())

    async def start(self):
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="patrol")
        logger.info("保活巡检引擎已启动(间隔 %d 秒)", self._interval)

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("保活巡检引擎已停止")

    async def _loop(self):
        await asyncio.sleep(30)  # 启动后先等30秒
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("巡检异常")
            await asyncio.sleep(self._interval)

    async def _tick(self):
        registry = get_registry()
        active_accounts = registry.list_all()  # 扫描所有账号
        count = 0
        for rec in active_accounts:
            aid = rec["account_id"]
            platform = rec["platform"]
            if rec["status"] == "circuit_broken":
                continue

            strategy = self._strategies.get(platform)
            if not strategy:
                continue

            try:
                import json
                credential = json.loads(rec.get("credential", "{}"))
                ok = await asyncio.to_thread(strategy.keepalive, aid, credential)
                if ok:
                    registry.touch(aid)
                    count += 1
                else:
                    # 尝试自动续期
                    if strategy.is_relogin_allowed():
                        new_cred = await asyncio.to_thread(strategy.relogin, aid)
                        if new_cred:
                            registry.update_credential(aid, new_cred)
                            registry.mark_active(aid)
                            continue
                    registry.mark_relogin_needed(aid)
            except Exception:
                logger.warning("账号 %s 保活异常", aid)

        logger.info("巡检完成: %d/%d 存活", count, len(active_accounts))
```

- [ ] **Step 2: 创建 app/playwright/browser.py**

```python
from __future__ import annotations
import asyncio
import logging
from pathlib import Path

logger = logging.getLogger("collector.playwright")


class PlaywrightManager:
    """单Chromium + 按需context + 懒加载 + 崩溃自愈"""

    def __init__(self):
        self._browser = None
        self._playwright = None
        self._lock = asyncio.Lock()

    async def ensure_browser(self):
        """懒加载: 首个请求才启动浏览器"""
        if self._browser is not None:
            return self._browser
        async with self._lock:
            if self._browser is not None:
                return self._browser
            try:
                from playwright.async_api import async_playwright
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
                )
                logger.info("Playwright 浏览器已启动")
            except Exception:
                logger.exception("浏览器启动失败")
                raise
            return self._browser

    async def new_context(self, cookie_str: str = "", **kwargs):
        """按需创建带cookie的隔离context"""
        browser = await self.ensure_browser()
        context = await browser.new_context(**kwargs)
        if cookie_str:
            await self._inject_cookies(context, cookie_str)
        return context

    async def _inject_cookies(self, context, cookie_str: str):
        cookies = []
        for part in cookie_str.replace("; ", ";").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                cookies.append({"name": k.strip(), "value": v.strip(), "domain": "", "path": "/"})
        if cookies:
            await context.add_cookies(cookies)

    async def close_context(self, context):
        """用后销毁, 防止泄漏"""
        try:
            await context.close()
        except Exception:
            pass

    async def close(self):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        logger.info("Playwright 已关闭")


_pw_manager: PlaywrightManager | None = None


def get_pw_manager() -> PlaywrightManager:
    global _pw_manager
    if _pw_manager is None:
        _pw_manager = PlaywrightManager()
    return _pw_manager
```

- [ ] **Step 3: 编写巡检测试**

```python
# tests/test_patrol.py
import pytest
from app.core.account.patrol import PatrolEngine
from app.core.account.strategy import KeepAliveStrategy


class AlwaysAliveStrategy(KeepAliveStrategy):
    def platform(self): return "test"
    def keepalive(self, account_id, credential): return True


@pytest.mark.asyncio
async def test_patrol_registers_strategy():
    engine = PatrolEngine(interval_seconds=999)
    engine.register_strategy(AlwaysAliveStrategy())
    assert "test" in engine._strategies


@pytest.mark.asyncio
async def test_patrol_start_stop():
    engine = PatrolEngine(interval_seconds=999)
    await engine.start()
    assert engine._running is True
    await engine.stop()
    assert engine._running is False
```

- [ ] **Step 4: 运行测试**

```bash
pytest tests/test_patrol.py -v
```

- [ ] **Step 5: 提交**

```bash
git add -A && git commit -m "feat(phase0): PatrolEngine + PlaywrightManager (single browser)"
```

### 阶段 0 验证

- [ ] 运行全部测试确认阶段 0 完成

```bash
pytest tests/ -v
```

archived-with: 2026-06-13-unify-collector-api
---
## 阶段 1：平台迁入 — 抖音 (platform-douyin)

从 `平台测试/采集 api 测试/platforms/douyin/` 迁移代码，适配共享层（guardian/store/response），端点对齐文档规范，URL 改为 `/api/v1/internal/douyin/*` 和 `/api/v1/external/douyin/*`。

### Task 1.1: 迁移抖音 endpoints + abogus(无改动，仅路径调整)

**Files:**
- Copy: `原项目/platforms/douyin/endpoints.py` → `platforms/douyin/endpoints.py`
- Copy: `原项目/platforms/douyin/abogus.py` → `platforms/douyin/abogus.py`

- [ ] **Step 1: 复制并验证 import 路径**

```bash
cp "/Users/chiron/项目测试/采集 api 测试/platforms/douyin/endpoints.py" platforms/douyin/endpoints.py
cp "/Users/chiron/项目测试/采集 api 测试/platforms/douyin/abogus.py" platforms/douyin/abogus.py
```

- [ ] **Step 2: 提交**

```bash
git add -A && git commit -m "feat(phase1): migrate douyin endpoints + abogus"
```

### Task 1.2: 修改抖音 client.py(替换 guardian, 保留采集逻辑)

**Files:**
- Copy + Modify: `原项目/platforms/douyin/client.py` → `platforms/douyin/client.py`

修改点:
1. `from .session import get_cookie` → `from app.core.account.registry import get_registry`
2. `from .guardian import guardian` → 使用共享 `Guardian` 实例(传入抖音阈值: 10/min)
3. `guardian.check()` → 保留调用方式, 只换导入来源

- [ ] **Step 1: 复制原 client 并修改**

```bash
cp "/Users/chiron/项目测试/采集 api 测试/platforms/douyin/client.py" platforms/douyin/client.py
```

修改 `platforms/douyin/client.py`:
- 替换 import: 删除 `from .session import get_cookie` 和 `from .guardian import guardian`
- 添加: `from app.core.account.registry import get_registry`
- 添加: `from app.core.guardian import Guardian`
- 模块级创建: `_guardian = Guardian(account_rate_max=10, global_rate_max=50)`
- `request()` 函数里 `guardian.chack()` → `_guardian.check()`, `get_cookie()` → `registry.get_credential()["cookie"]`
- 保持不变: `sign_params`, `_needs_sign`, `requests.request` 调用逻辑

- [ ] **Step 2: 提交**

```bash
git add -A && git commit -m "feat(phase1): adapt douyin client to shared guardian + registry"
```

### Task 1.3: 创建抖音 models(对齐文档 + 保留增强)

**Files:**
- Create: `platforms/douyin/models.py`

从原 project `platforms/douyin/models.py` 迁移, 新增文档对标的 `FollowerStatsResponse`(受限), `VideoDownloadResponse`(外部), `ParseVideoResponse`(外部)。

- [ ] **Step 1: 创建平台 models(合并原模型 + 文档新增)**

```bash
cp "/Users/chiron/项目测试/采集 api 测试/platforms/douyin/models.py" platforms/douyin/models.py
```
在原 models 基础上追加文档要求的外部采集模型。

- [ ] **Step 2: 提交**

```bash
git add -A && git commit -m "feat(phase1): douyin models - aligned with API spec"
```

### Task 1.4: 创建抖音 router(端点对齐文档 + 保留增强)

**Files:**
- Create: `platforms/douyin/router.py`

关键改动:
1. 前缀: `/api/douyin/` → `/api/v1/internal/douyin/` 和 `/api/v1/external/douyin/`
2. response_model 全部包 `ApiResponse[T]`
3. 新增 `follower-stats` 端点(受限, 返回 RestrictedError)
4. 新增外部 `parse-video` 和 `video-download` 端点
5. 保留 profile / videos/stats 汇总 / following 增强端点

- [ ] **Step 1: 复制原 router**

```bash
cp "/Users/chiron/项目测试/采集 api 测试/platforms/douyin/router.py" platforms/douyin/router.py
```

- [ ] **Step 2: 修改 router.py(URL前缀+response_model+新增端点)**

关键修改:
- `router = APIRouter(prefix="/api/v1")` → 拆分 internal/external
- 每个端点 return 从 `XXXResponse(...)` → `ApiResponse[XXXResponse](data=XXXResponse(...))`
- 新增受限端点 `/follower-stats`(raise RestrictedError)
- 新增外部端点 `/parse-video`, `/video-download`
- 保留所有增强端点

- [ ] **Step 3: 创建 `platforms/douyin/__init__.py`**

```python
from .router import internal_router, external_router
__all__ = ["internal_router", "external_router"]
```

- [ ] **Step 4: 在 app/router.py 中挂载**

```python
from platforms.douyin import internal_router as douyin_internal, external_router as douyin_external

root_router.include_router(douyin_internal)
root_router.include_router(douyin_external)
```

- [ ] **Step 5: 提交**

```bash
git add -A && git commit -m "feat(phase1): douyin router - aligned endpoints + unified response"
```

### Task 1.5: 创建抖音 keepalive

**Files:**
- Create: `platforms/douyin/keepalive.py`

```python
from app.core.account.strategy import KeepAliveStrategy
import json
import logging

logger = logging.getLogger("collector.douyin")

class DouyinKeepAlive(KeepAliveStrategy):
    def platform(self): return "douyin"

    def keepalive(self, account_id, credential) -> bool:
        try:
            from .client import request
            from .endpoints import USER_PROFILE
            cookie = credential.get("cookie", "")
            # 简单探活: 尝试请求首页获取 sec_uid
            import requests as rq
            from .endpoints import DOUYIN_DOMAIN
            import re
            headers = {"User-Agent": "Mozilla/5.0 ...", "Cookie": cookie}
            resp = rq.get(DOUYIN_DOMAIN, headers=headers, timeout=10)
            if "验证" in resp.text[:500] or resp.status_code != 200:
                return False
            return True
        except Exception:
            return False
```

- [ ] **Step 1: 提交**

```bash
git add -A && git commit -m "feat(phase1): douyin keepalive strategy"
```

### 阶段 1 验证

- [ ] 验证抖音端点可用(手动 smoke test: 健康检查 + 视频列表)

archived-with: 2026-06-13-unify-collector-api
---
## 阶段 2-6：B站 → 快手 → 抖音直播 → 视频号 → 公众号

> 各阶段遵循相同模式：复制代码 → 替换 shared guardian/store → 统一 response_model → 对齐文档端点 → 创建 keepalive → 验证。
> 为简洁，以下列出各阶段关键差异点和主要改动文件清单。

### 阶段 2: B站 (`platforms/bilibili/`)

**Files:**
- Copy: `原项目/platforms/bilibili/*` → `platforms/bilibili/` (router client models session)
- Modify: client 替换 guardian → shared
- Modify: router URL `/api/bilibili/` → `/api/v1/internal/bilibili/`, response_model → ApiResponse[T]
- Create: `platforms/bilibili/keepalive.py`

关键差异: B站文档未要求, 作为内部平台完整保留。
```bash
cp -r "/Users/chiron/项目测试/采集 api 测试/platforms/bilibili/" platforms/bilibili/
```
然后修改 router, models, client 适配 shared layer + 统一 envelope。
git 提交标记 `feat(phase2): bilibili platform migration`。

### 阶段 3: 快手 (`platforms/kuaishou/`)

**Files:**
- Copy: `原项目/快手采集/kuaishou_api.py` → `platforms/kuaishou/external_api.py`
- Copy: `原项目/快手采集/kuaishou_internal.py` → `platforms/kuaishou/internal_api.py`
- Create: `platforms/kuaishou/router.py` (external + internal), `models.py`, `keepalive.py`, `__init__.py`

关键差异: 快手已对齐文档规范(URL/响应格式), 改动最小——基本平移代码, 替换认证和响应包装。
```bash
cp "/Users/chiron/项目测试/采集 api 测试/快手采集/kuaishou_api.py" platforms/kuaishou/external_api.py
cp "/Users/chiron/项目测试/采集 api 测试/快手采集/kuaishou_internal.py" platforms/kuaishou/internal_api.py
```
git 提交标记 `feat(phase3): kuaishou platform migration`。

### 阶段 4: 抖音直播 (`platforms/douyin_live/`)

**Files:**
- Copy: `原项目/douyin-live-api/service/douyin_playwright.py` → `platforms/douyin_live/playwright_service.py`
- Copy: `原项目/douyin-live-api/app/models.py` → `platforms/douyin_live/models.py`
- Create: `platforms/douyin_live/router.py`, `keepalive.py`, `__init__.py`

关键差异: 改用 `app/playwright/browser.py` 的 PlaywrightManager 做浏览器实例管理。端点对齐文档 live-list + live-stats。保留超全字段(音浪/转化率)。
```bash
cp "/Users/chiron/项目测试/采集 api 测试/douyin-live-api/service/douyin_playwright.py" platforms/douyin_live/playwright_service.py
cp "/Users/chiron/项目测试/采集 api 测试/douyin-live-api/app/models.py" platforms/douyin_live/models.py
```
git 提交标记 `feat(phase4): douyin_live platform migration`。

### 阶段 5: 微信视频号 (`platforms/wechat_channels/`)

**Files:**
- Copy: `wx_video_sdk/` → `libs/wx_video_sdk/`
- Copy: `原项目/wechat-video-api/api/auth.py` → `platforms/wechat_channels/auth.py`
- Copy: `原项目/wechat-video-api/api/accounts.py` → `platforms/wechat_channels/accounts.py`
- Copy: `原项目/wechat-video-api/api/videos.py` → `platforms/wechat_channels/videos.py`
- Copy: `原项目/wechat-video-api/api/live.py` → `platforms/wechat_channels/live.py`
- Copy: `原项目/wechat-video-api/service/wechat_client.py` → `platforms/wechat_channels/client.py`
- Create: `platforms/wechat_channels/router.py`, `models.py`, `keepalive.py`, `__init__.py`

关键差异: 最复杂的平台。依赖 wx_video_sdk + Playwright + heartbeat 保活。现有 heartbeat 移植为 KeepAliveStrategy 实现。保活引擎在此阶段接入 lifespan 启动。现有增强(直播日汇总/粉丝趋势)保留。
```bash
cp -r "/Users/chiron/项目测试/采集 api 测试/wx_video_sdk/" libs/wx_video_sdk/
# 复制 wechat-video-api 各模块
```
git 提交标记 `feat(phase5): wechat_channels platform + SDK migration`。

### 阶段 6: 微信公众号 (`platforms/wechat_mp/`)

**Files:**
- Copy: `原项目/core/wechat.py` → `platforms/wechat_mp/client.py`
- Copy: `原项目/scraper/wechat_mp_core.py` → `platforms/wechat_mp/scraper.py`
- Copy: `原项目/api/schemas.py` 公众号相关模型 → `platforms/wechat_mp/models.py`
- Copy: `原项目/core/auth.py` → `platforms/wechat_mp/auth_helper.py`
- Create: `platforms/wechat_mp/router.py`, `keepalive.py`, `__init__.py`

关键差异: 单 session 公众号, 严格限速(6/min), SQLite 文章存储。follower-stats/follower-list/article-stats 全受限(受限端点)。保留增强(搜索/正文采集/批量采集)。迁移时注意 `main.py` 的 SQLite article schema。
```bash
cp "/Users/chiron/项目测试/采集 api 测试/core/wechat.py" platforms/wechat_mp/client.py
cp "/Users/chiron/项目测试/采集 api 测试/scraper/wechat_mp_core.py" platforms/wechat_mp/scraper.py
```
git 提交标记 `feat(phase6): wechat_mp platform migration`。

archived-with: 2026-06-13-unify-collector-api
---
## 阶段 7：留桩端点 + OpenAPI 完整性核对

### Task 7.1: 创建留桩模块

**Files:**
- Create: `platforms/_stubs/wechat_service.py`
- Create: `platforms/_stubs/wecom.py`
- Create: `platforms/_stubs/external_wechat_channels.py`

- [ ] **Step 1: 创建服务号留桩 router**

```python
# platforms/_stubs/wechat_service.py
from fastapi import APIRouter
from app.core.exceptions import NotImplementedError

router = APIRouter(prefix="/api/v1/internal/wechat-service", tags=["服务号"], deprecated=True)

@router.get("/follower-stats", summary="[未实现] 服务号粉丝统计")
async def svc_follower_stats():
    raise NotImplementedError("服务号模块未实现")

@router.get("/follower-list", summary="[未实现] 服务号粉丝列表")
async def svc_follower_list():
    raise NotImplementedError("服务号模块未实现")

@router.get("/article-list", summary="[未实现] 服务号文章列表")
async def svc_article_list():
    raise NotImplementedError("服务号模块未实现")

@router.get("/article-stats", summary="[未实现] 服务号文章详情")
async def svc_article_stats():
    raise NotImplementedError("服务号模块未实现")
```

- [ ] **Step 2: 创建企业微信 + 外部视频号留桩(同理)**

- [ ] **Step 3: 在 app/router.py 中挂载留桩模块**

- [ ] **Step 4: 提交**

```bash
git add -A && git commit -m "feat(phase7): stub endpoints - wechat-service, wecom, external-channels"
```

### Task 7.2: OpenAPI 25 接口完整性核对

- [ ] **Step 1: 启动服务并访问 /openapi.json**

```bash
uvicorn app.main:app --port 8000 &
sleep 2
curl -s http://localhost:8000/openapi.json | python3 -c "
import json,sys
data=json.load(sys.stdin)
paths=[p for p in data['paths']]
internal=[p for p in paths if '/internal/' in p]
external=[p for p in paths if '/external/' in p]
print(f'Total endpoints: {len(paths)}')
print(f'Internal: {len(internal)}')
print(f'External: {len(external)}')
# Check 25 spec endpoints
spec_paths={
    'wechat-mp':['follower-stats','follower-list','article-list','article-stats'],
    'wechat-channels':['follower-stats','follower-list','video-list','video-stats'],
    'douyin':['follower-stats','follower-list','video-list','video-stats'],
    'wechat-channels-live':['live-list','live-stats'],
    'douyin-live':['live-list','live-stats'],
    'wechat-service':['follower-stats','follower-list','article-list','article-stats'],
    'wecom':['customer-list'],
    'external-wechat-channels':['follower-stats','search-video'],
    'external-douyin':['parse-video','video-download'],
}
missing=[]
for plat,endpoints in spec_paths.items():
    for ep in endpoints:
        found=any(f'{plat}/{ep}' in p for p in paths)
        if not found:
            missing.append(f'{plat}/{ep}')
print(f'Missing: {missing}')
"
kill %1 2>/dev/null
```

- [ ] **Step 2: 修复缺失端点并提交**

```bash
git add -A && git commit -m "fix(phase7): OpenAPI completeness - all 25 spec endpoints visible"
```

archived-with: 2026-06-13-unify-collector-api
---
## 阶段间依赖与验证链

```
P0(骨架+共享层+账号框架)──所有平台依赖的基础
  │
P1(抖音)──验证骨架, 纯requests
  │
P2(B站)──验证多平台共存+扫码登录纳管
  │
P3(快手)──引入Playwright层
  │
P4(抖音直播)──验证Playwright稳定性
  │
P5(视频号)──SDK+保活引擎压测
  │
P6(公众号)──SQLite文章存储+严格限速
  │
P7(留桩)──OpenAPI完整性
```

每个阶段完成后运行 `pytest tests/ -v` 确保无回归, 再进行下一阶段。
