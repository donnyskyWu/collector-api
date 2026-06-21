"""统一账号管理路由

/api/v1/accounts — 跨平台账号生命周期管理
所有平台共用同一套 CRUD，凭证内部格式因平台而异但外层次一致。
"""

from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal
from fastapi import APIRouter, Query

from app.core.account.registry import get_registry
from app.models.common import (
    ok, AccountImportRequest, AccountBatchImportRequest, AccountImportCookieRequest
)

router = APIRouter(prefix="/api/v1/accounts", tags=["账号管理"])


@router.get("")
async def list_accounts(
    page: int = Query(1, ge=1, description="页码 (从 1 开始)"),
    page_size: int = Query(20, ge=1, le=100, description="每页大小 (最大 100)"),
    platform: str = Query("", description="按平台筛选"),
    status: Literal["", "active", "cookie_expired", "relogin_needed", "circuit_broken"] = Query(""),
    keyword: str = Query("", description="按 nickname 模糊搜索"),
    sort_by: Literal["created_at", "last_alive", "nickname"] = Query("created_at"),
    order: Literal["asc", "desc"] = Query("desc"),
):
    reg = get_registry()
    accounts = reg.list_by_platform(platform) if platform else reg.list_all()

    if status:
        accounts = [a for a in accounts if a.get("status") == status]

    if keyword:
        kw = keyword.lower()
        accounts = [a for a in accounts
                    if kw in (a.get("nickname", "") or "").lower()
                    or kw in a.get("account_id", "").lower()]

    # 排序
    accounts.sort(key=lambda a: a.get(sort_by, "") or "", reverse=(order == "desc"))

    # 分页
    total = len(accounts)
    start_idx = (page - 1) * page_size
    items = [_account_summary(a) for a in accounts[start_idx:start_idx + page_size]]
    return ok(data={
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        "accounts": items,
    })


# ─── 固定路径必须放在 /{account_id} 之前，否则会被参数路由吞掉 ───

@router.post("/batch-import", summary="批量导入账号 (最多 50 条/请求)")
async def batch_import_accounts(body: AccountBatchImportRequest):
    """200 号场景下避免循环 HTTP 调用。返回成功/失败明细。"""
    reg = get_registry()
    created: list[dict] = []
    failed: list[dict] = []
    for i, item in enumerate(body.items):
        try:
            aid = reg.create(
                platform=item.platform,
                credential=item.credential,
                identity=item.identity or {},
                nickname=item.nickname or item.platform,
            )
            created.append({"index": i, "account_id": aid, "platform": item.platform,
                            "nickname": item.nickname or item.platform})
        except Exception as e:
            failed.append({"index": i, "error": str(e), "code": "REGISTRY_ERROR"})

    return ok(data={
        "total": len(body.items),
        "created": len(created),
        "failed": len(failed),
        "succeeded": created,
        "errors": failed,
    })


# ─── 固定路径必须放在 /{account_id} 之前，否则会被参数路由吞掉 ───
@router.post("/import")
async def import_account(body: AccountImportRequest):
    reg = get_registry()
    account_id = reg.create(
        platform=body.platform,
        credential=body.credential,
        identity=body.identity or {},
        nickname=body.nickname or body.platform,
    )
    return ok(data={"account_id": account_id, "platform": body.platform, "status": "active"})


# ─── 单 cookie 字符串导入（仅 douyin / kuaishou）──
# 用户从浏览器 F12 → Network → Cookie 复制 "k=v; k2=v2" 即可,无需拼 JSON

_PLATFORM_REQUIRED_COOKIES: dict[str, list[str]] = {
    "douyin": ["sessionid"],
    "kuaishou": ["passToken", "userId", "kuaishou.web.cp.api_st"],
}


@router.post("/import-cookie",
             summary="单 cookie 字符串导入 (仅 douyin / kuaishou)",
             description="从浏览器 F12 复制的 cookie 字符串直接入库,服务端归一化 credential,"
                         "导入后立即探活,过期 cookie 标为 relogin_needed。")
async def import_cookie(body: AccountImportCookieRequest):
    cookie_str = body.cookie.strip()
    required = _PLATFORM_REQUIRED_COOKIES.get(body.platform, [])
    missing = [k for k in required if k not in cookie_str]
    if missing:
        from app.core.exceptions import ParamError
        raise ParamError(
            f"{body.platform} cookie 缺少必填字段: {', '.join(missing)}。"
            f"请在浏览器 F12 → Application → Cookies 完整复制后重试。"
        )

    reg = get_registry()
    # 归一化: cookie 字符串 + 解析后 dict 双备份
    cookie_dict: dict[str, str] = {}
    for part in cookie_str.replace("; ", ";").split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            cookie_dict[k.strip()] = v.strip()
    credential = {
        "cookie": cookie_str,
        "cookies": cookie_dict,  # 兼容 kuaishou internal_api 的 list 格式
        "cookie_str": cookie_str,
        "source": "manual_paste",
    }
    account_id = reg.create(
        platform=body.platform,
        credential=credential,
        identity={},
        nickname=body.nickname or body.platform,
    )

    # 立即探活: 失败标 relogin_needed
    probe_status, probe_detail = await _probe_account(body.platform, account_id, cookie_str)
    if probe_status == "active":
        reg.mark_active(account_id)
    else:
        reg.mark_relogin_needed(account_id)
        return ok(data={
            "account_id": account_id,
            "platform": body.platform,
            "status": "relogin_needed",
            "probe": probe_detail,
            "hint": "cookie 已入库,但探活失败。请在浏览器中重新登录后再次粘贴最新 cookie。",
        })
    return ok(data={
        "account_id": account_id,
        "platform": body.platform,
        "status": "active",
        "probe": probe_detail,
    })


async def _probe_account(platform: str, account_id: str, cookie_str: str) -> tuple[str, str]:
    """导入后立即探活。返回 (status, detail)。
    status: 'active' | 'relogin_needed'
    """
    import logging
    logger = logging.getLogger("collector.accounts")
    try:
        if platform == "douyin":
            # 调用 douyin profile 探活 (会使用 account_id 找到 credential)
            from platforms.douyin.client import request as dy_request
            from platforms.douyin.endpoints import USER_PROFILE
            # sec_uid 缺省时用占位 (探活主要看 cookie 是否被拒)
            data = dy_request(account_id, USER_PROFILE, {"sec_user_id": account_id[:20]})
            if data.get("user"):
                return "active", "douyin profile 探活成功"
            return "relogin_needed", "douyin 响应无 user 字段,cookie 可能过期"
        elif platform == "kuaishou":
            # 快手用 video-list 探活 (不依赖 sec_uid)
            from platforms.kuaishou.internal_api import KuaishouInternalClient
            client = KuaishouInternalClient(cookie_str)
            try:
                result = await client.get_video_list("", 1)
                # 平台返 200 即视为 cookie 有效
                if result.get("code") == 0:
                    return "active", "kuaishou video-list 探活成功"
                return "relogin_needed", f"kuaishou 响应 code={result.get('code')}"
            finally:
                await client.close()
        return "active", "未配置探活,默认 active"
    except Exception as e:
        logger.warning("账号 %s 探活失败: %s", account_id, e)
        return "relogin_needed", f"探活异常: {type(e).__name__}: {str(e)[:200]}"


@router.get("/health", include_in_schema=False)
async def accounts_health():
    from app.core.account.registry import get_registry
    reg = get_registry()
    now = datetime.now(timezone.utc)  # UTC 时区
    items = []
    for a in reg.list_all():
        last_alive = a.get("last_alive", "")
        hours_ago = None
        if last_alive:
            try:
                # 历史数据是 naive datetime,假设为 UTC
                dt = datetime.strptime(last_alive, "%Y-%m-%d %H:%M:%S")
                dt = dt.replace(tzinfo=timezone.utc)
                hours_ago = round((now - dt).total_seconds() / 3600, 1)
            except ValueError:
                pass
        items.append({
            "account_id": a["account_id"],
            "platform": a["platform"],
            "nickname": a.get("nickname", ""),
            "status": a.get("status", "unknown"),
            "last_alive": last_alive,
            "hours_since_alive": hours_ago,
            "alive": hours_ago is not None and hours_ago < 2,
        })
    return ok(data={"summary": reg.health_summary(), "accounts": items})


@router.get("/relogin", include_in_schema=False)
async def accounts_relogin():
    from app.core.account.registry import get_registry
    reg = get_registry()
    needing = reg.list_needing_relogin()
    return ok(data={
        "total": len(needing),
        "accounts": [_account_summary(a) for a in needing],
    })


# ─── 参数化路径放在最后 ───
@router.get("/{account_id}")
async def get_account(account_id: str):
    reg = get_registry()
    rec = reg.get(account_id)
    if not rec:
        from app.core.exceptions import NotFoundError
        raise NotFoundError("账号不存在")
    return ok(data=_account_summary(rec))


@router.delete("/{account_id}")
async def delete_account(account_id: str):
    reg = get_registry()
    deleted = reg.delete(account_id)
    if not deleted:
        from app.core.exceptions import NotFoundError
        raise NotFoundError("账号不存在")
    return ok(data={"account_id": account_id, "deleted": True})


# ─── 辅助 ──────────────────────────────────────────────────

def _account_summary(rec: dict) -> dict:
    return {
        "account_id": rec.get("account_id", ""),
        "platform": rec.get("platform", ""),
        "nickname": rec.get("nickname", ""),
        "status": rec.get("status", ""),
        "last_alive": rec.get("last_alive", ""),
        "created_at": rec.get("created_at", ""),
    }
