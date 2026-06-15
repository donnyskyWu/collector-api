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


# ── OK 响应工厂 ──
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
            from platforms.bilibili.keepalive import BilibiliKeepAlive
            patrol_engine.register_strategy(BilibiliKeepAlive())
        except Exception as e:
            logger.warning("B站保活策略加载失败: %s", e)

        try:
            from platforms.kuaishou.keepalive import KuaishouKeepAlive
            patrol_engine.register_strategy(KuaishouKeepAlive())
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
            from platforms.xiaohongshu.keepalive import XiaohongshuKeepAlive
            patrol_engine.register_strategy(XiaohongshuKeepAlive())
        except Exception as e:
            logger.warning("小红书保活策略加载失败: %s", e)

        await patrol_engine.start()
    except Exception as e:
        logger.warning("保活引擎启动失败: %s", e)

    logger.info("服务就绪, 监听 %s:%d", settings.HOST, settings.PORT)
    logger.info("=" * 50)
    yield
    # 关闭保活引擎
    if patrol_engine:
        await patrol_engine.stop()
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
            "code": 40006, "message": "服务器内部错误",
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


@app.get("/api/accounts/health")
async def api_accounts_health():
    """账号健康仪表盘 — 每个账号的存活状态与最后保活时间"""
    from app.core.account.registry import get_registry
    from datetime import datetime
    reg = get_registry()
    now = datetime.now()
    accounts = []
    for a in reg.list_all():
        last_alive = a.get("last_alive", "")
        hours_ago = None
        if last_alive:
            try:
                dt = datetime.strptime(last_alive, "%Y-%m-%d %H:%M:%S")
                hours_ago = round((now - dt).total_seconds() / 3600, 1)
            except ValueError:
                pass
        accounts.append({
            "account_id": a["account_id"],
            "platform": a["platform"],
            "nickname": a.get("nickname", ""),
            "status": a.get("status", "unknown"),
            "last_alive": last_alive,
            "hours_since_alive": hours_ago,
            "alive": hours_ago is not None and hours_ago < 2,  # 2小时内探活过
        })
    summary = reg.health_summary()
    return _ok(data={"summary": summary, "accounts": accounts})


@app.get("/api/accounts/relogin")
async def api_accounts_relogin():
    """待重新授权的账号列表 — 聚合平台批量重登入口"""
    from app.core.account.registry import get_registry
    reg = get_registry()
    needing = reg.list_needing_relogin()
    return _ok(data={
        "total": len(needing),
        "accounts": [{
            "account_id": a["account_id"],
            "platform": a["platform"],
            "nickname": a.get("nickname", ""),
            "status": a.get("status", ""),
            "last_alive": a.get("last_alive", ""),
        } for a in needing],
    })


if __name__ == "__main__":
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
