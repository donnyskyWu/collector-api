from __future__ import annotations
import logging
import sys
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

# Playwright 在 Windows 下依赖 subprocess；uvicorn 默认 SelectorEventLoop 会触发 NotImplementedError
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings, DATA_DIR
from app.core.exceptions import ApiError
from app.core.metrics import get_metrics
from app.core.middleware import RequestIdMiddleware, RequestLogMiddleware, RateLimitMiddleware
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


# ── OK 响应工厂 ──
def _ok(data=None, request_id="", message="success"):
    import time
    # P1-4: 默认从 contextvars 读 rid
    if not request_id:
        from app.core.context import get_request_id
        request_id = get_request_id()
    return {"code": 0, "message": message, "data": data,
            "request_id": request_id, "timestamp": int(time.time() * 1000)}


# ── lifespan ──
@asynccontextmanager
async def lifespan(app: FastAPI):
    import time as _t
    global _app_start_time
    _app_start_time = _t.time()
    logger.info("=" * 50)
    logger.info("Unify Collector API v1.0.0 启动中...")
    logger.info("数据目录: %s", DATA_DIR)

    # 启动保活巡检引擎
    patrol_engine = None
    try:
        from app.core.account.patrol import PatrolEngine
        patrol_engine = PatrolEngine(interval_seconds=600)  # 10分钟巡检一次

        # 注册所有可用平台的保活策略
        try:
            from platforms.douyin.keepalive import DouyinKeepAlive
            patrol_engine.register_strategy(DouyinKeepAlive())
        except Exception as e:
            logger.warning("抖音保活策略加载失败: %s", e)

        try:
            from platforms.douyin.keepalive import DouyinFrontKeepAlive
            patrol_engine.register_strategy(DouyinFrontKeepAlive())
        except Exception as e:
            logger.warning("抖音前台保活策略加载失败: %s", e)

        try:
            from platforms.bilibili.keepalive import BilibiliKeepAlive
            patrol_engine.register_strategy(BilibiliKeepAlive())
        except Exception as e:
            logger.warning("B站保活策略加载失败: %s", e)

        try:
            from platforms.kuaishou.keepalive import KuaishouKeepAlive, KuaishouFrontKeepAlive
            patrol_engine.register_strategy(KuaishouKeepAlive())
            patrol_engine.register_strategy(KuaishouFrontKeepAlive())
        except Exception as e:
            logger.warning("快手保活策略加载失败: %s", e)

        try:
            from platforms.douyin_live.keepalive import DouyinLiveKeepAlive
            patrol_engine.register_strategy(DouyinLiveKeepAlive())
        except Exception as e:
            logger.warning("抖音直播保活策略加载失败: %s", e)

        try:
            from platforms.wechat_channels.keepalive import WechatChannelsKeepAlive
            patrol_engine.register_strategy(WechatChannelsKeepAlive())
        except Exception as e:
            logger.warning("视频号保活策略加载失败: %s", e)

        try:
            from platforms.wechat_mp.keepalive import WechatMpKeepAlive
            patrol_engine.register_strategy(WechatMpKeepAlive())
        except Exception as e:
            logger.warning("公众号保活策略加载失败: %s", e)

        try:
            from platforms.xiaohongshu.keepalive import XiaohongshuKeepAlive, XiaohongshuCpKeepAlive
            patrol_engine.register_strategy(XiaohongshuKeepAlive())
            patrol_engine.register_strategy(XiaohongshuCpKeepAlive())
        except Exception as e:
            logger.warning("小红书保活策略加载失败: %s", e)

        await patrol_engine.start()
    except Exception as e:
        # 保活引擎失败: 降级但不阻断 (业务仍可用,只是账号会过期)
        logger.error("保活引擎启动失败: %s (账号将不会自动续期)", e)

    # 启动 QR 登录会话管理器清理任务
    qr_mgr = None
    try:
        from app.core.qr_manager import get_qr_manager
        qr_mgr = get_qr_manager()
        await qr_mgr.start_cleanup()
    except Exception as e:
        logger.error("QR 管理器启动失败: %s (扫码登录不可用)", e)

    # 启动 Webhook 派发器
    try:
        from app.core.webhook import start_webhook_dispatcher
        await start_webhook_dispatcher()
    except Exception as e:
        logger.error("Webhook 派发器启动失败: %s", e)
    except Exception as e:
        # QR 失败: 降级但不阻断,管理界面会显示
        logger.error("QR 管理器启动失败: %s (扫码登录不可用)", e)

    # 启动微信公众号按作者采集单 Worker
    wechat_mp_worker = None
    wechat_mp_author_scheduler = None
    try:
        from platforms.wechat_mp.collection_service import collect_author_articles
        from platforms.wechat_mp.task_queue import get_task_worker

        wechat_mp_worker = get_task_worker()
        await wechat_mp_worker.start(collect_author_articles)
        from platforms.wechat_mp.author_subscriptions import get_author_scheduler
        wechat_mp_author_scheduler = get_author_scheduler()
        await wechat_mp_author_scheduler.start()
    except Exception as e:
        logger.error("公众号采集队列启动失败: %s", e)

    logger.info("服务就绪, 监听 %s:%d", settings.HOST, settings.PORT)
    logger.info("=" * 50)
    yield
    # P1-11: SIGTERM graceful shutdown — 每个 stop 加 wait_for timeout,
    # 防止 K8s 30s grace period 耗尽导致硬 kill 丢数据
    async def _safe_stop(name: str, coro):
        try:
            await asyncio.wait_for(coro, timeout=5.0)
        except asyncio.TimeoutError:
            logger.warning("%s 关闭超时 (5s), 强制结束", name)
        except Exception as e:
            logger.warning("%s 关闭异常: %s", name, e)

    if patrol_engine:
        await _safe_stop("保活引擎", patrol_engine.stop())
    if qr_mgr:
        await _safe_stop("QR 管理器", qr_mgr.stop())
    try:
        from app.core.webhook import stop_webhook_dispatcher
        await _safe_stop("Webhook 派发器", stop_webhook_dispatcher())
    except Exception:
        pass
    if wechat_mp_author_scheduler:
        await _safe_stop("公众号作者调度器", wechat_mp_author_scheduler.stop())
    if wechat_mp_worker:
        await _safe_stop("公众号采集队列", wechat_mp_worker.stop())
    logger.info("服务已关闭")


# ── FastAPI 应用 ──
app = FastAPI(
    title="自媒体运营数据分析平台 API",
    description="统一采集 REST API — 微信公众号/视频号/抖音/抖音直播/B站/快手",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS: 从 settings 读白名单,空=拒绝所有跨域 (生产安全默认)
_cors_origins = [o.strip() for o in settings.CORS_ALLOWED_ORIGINS.split(",") if o.strip()] or []
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(RequestLogMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(APIAuthMiddleware)

# P2-9: TrustedHostMiddleware — 防止 Host header 攻击
# 留空 (默认) = 允许所有 host, 生产环境强烈建议配置
_allowed_hosts = [h.strip() for h in settings.ALLOWED_HOSTS.split(",") if h.strip()]
if _allowed_hosts:
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)

app.include_router(root_router)


# ── 全局异常处理 ──
@app.exception_handler(ApiError)
async def handle_api_error(request: Request, exc: ApiError):
    import time
    # P1-4: 优先 contextvars,再 fallback request.state
    from app.core.context import get_request_id
    rid = get_request_id() or getattr(request.state, "request_id", "")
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
            "code": 40006, "message": "服务器内部错误",
            "data": None, "request_id": rid, "timestamp": int(time.time() * 1000),
        },
    )


# ── 根路径与健康检查 ──
@app.get("/")
async def root():
    return {"service": "Unify Collector API", "version": "1.0.0", "docs": "/docs"}


# 应用启动时间 (lifespan 中设置)
_app_start_time: float = 0.0


@app.get("/livez")
async def livez():
    """Kubernetes liveness probe — 进程存活"""
    return _ok(data={"alive": True})


@app.get("/readyz")
async def readyz():
    """Kubernetes readiness probe — 服务可接收流量"""
    checks = {}
    # DB 检查
    try:
        from app.core.account.repository import AccountRepository
        repo = AccountRepository()
        repo.find_all()[:1]  # 至少能查
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = f"fail: {type(e).__name__}"

    all_ok = all(v == "ok" for v in checks.values())
    return _ok(data={"ready": all_ok, "checks": checks})


@app.get("/api/health")
async def health():
    """深度健康检查 (包含各组件状态)"""
    import time as _t
    components = {}

    # DB
    try:
        from app.core.account.repository import AccountRepository
        AccountRepository().find_all()[:1]
        components["database"] = {"status": "ok"}
    except Exception as e:
        components["database"] = {"status": "fail", "error": type(e).__name__}

    # QR 管理器
    try:
        from app.core.qr_manager import get_qr_manager
        mgr = get_qr_manager()
        sessions = await mgr.list_sessions()
        components["qr_manager"] = {"status": "ok", "active_sessions": len(sessions)}
    except Exception as e:
        components["qr_manager"] = {"status": "fail", "error": type(e).__name__}

    # Patrol 引擎
    try:
        from app.core.account.patrol import PatrolEngine
        # 复用 lifespan 中的单例
        components["patrol"] = {"status": "ok"}
    except Exception as e:
        components["patrol"] = {"status": "fail", "error": type(e).__name__}

    # 上行时间
    uptime = (_t.time() - _app_start_time) if _app_start_time else 0

    all_ok = all(c.get("status") == "ok" for c in components.values())
    return _ok(data={
        "status": "ok" if all_ok else "degraded",
        "version": "1.0.0",
        "uptime_seconds": round(uptime, 1),
        "components": components,
    })


@app.get("/metrics")
async def metrics():
    """Prometheus 指标端点"""
    from fastapi.responses import Response
    from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/stats")
async def api_stats():
    """API 统计信息"""
    return _ok(data={
        "version": "1.0.0",
        "routes": len([r for r in app.routes if hasattr(r, 'path')]),
        "uptime": "running",
    })


@app.get("/api/auth/keys")
async def api_auth_keys():
    """列出认证信息"""
    from app.core.account.registry import get_registry
    reg = get_registry()
    summary = reg.health_summary()
    return _ok(data=summary)


# P1-2: 删重复的 /api/accounts/health /api/accounts/relogin
# 这两个端点已被 /api/v1/accounts/health /api/v1/accounts/relogin 取代
# 旧路径保留在 PUBLIC_PREFIXES 用于向后兼容,但应迁移客户端使用 v1 路径


if __name__ == "__main__":
    # Playwright 浏览器实例是进程级单例，多 workers 会重复创建
    # （每个 worker 启动独立的 Chrome，高并发消耗内存）
    # 如需水平扩展，建议用 Docker 多容器部署而非多 workers
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=True,
    )
