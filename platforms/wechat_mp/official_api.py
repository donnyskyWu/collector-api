"""微信公众号官方 API 封装（AppID + AppSecret → access_token）。

适用场景：已认证的公众号/服务号，通过官方 API 获取：
- 粉丝列表（全量 openid）+ 粉丝详情
- 文章数据统计（阅读/分享/收藏）
- 用户分析数据（新增关注/取关/净增）
- 素材列表

前提：
1. 公众号后台「设置与开发 → 基本配置」获取 AppID 和 AppSecret
2. 服务器 IP 已加入 IP 白名单
3. 公众号已完成认证（数据统计接口需要）
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

logger = logging.getLogger("collector.wechat_mp.official")

# ─── access_token 缓存 ────────────────────────────────────────────
# 按 appid 缓存 access_token，2 小时有效，提前 5 分钟刷新
_token_cache: dict[str, dict] = {}  # {appid: {"access_token": ..., "expires_at": ...}}

WX_API_BASE = "https://api.weixin.qq.com"


def _get_access_token(appid: str, secret: str) -> str:
    """获取 access_token（带缓存，提前 5 分钟刷新）"""
    cached = _token_cache.get(appid)
    if cached and cached.get("expires_at", 0) > time.time() + 300:
        return cached["access_token"]

    url = f"{WX_API_BASE}/cgi-bin/token"
    params = {
        "grant_type": "client_credential",
        "appid": appid,
        "secret": secret,
    }
    with httpx.Client(timeout=15, verify=False) as client:
        resp = client.get(url, params=params)
        data = resp.json()

    if "access_token" not in data:
        errcode = data.get("errcode", 0)
        errmsg = data.get("errmsg", "unknown")
        raise RuntimeError(f"获取 access_token 失败: errcode={errcode}, errmsg={errmsg}")

    _token_cache[appid] = {
        "access_token": data["access_token"],
        "expires_at": time.time() + data.get("expires_in", 7200),
    }
    logger.info("access_token 刷新成功 (appid=%s...)", appid[:6])
    return data["access_token"]


def _api_request(method: str, path: str, access_token: str,
                 params: dict | None = None, json_body: dict | None = None,
                 timeout: int = 15) -> dict:
    """统一微信 API 请求，自动带 access_token + 错误处理"""
    url = f"{WX_API_BASE}{path}"
    if params is None:
        params = {}
    params["access_token"] = access_token

    with httpx.Client(timeout=timeout, verify=False) as client:
        if method == "GET":
            resp = client.get(url, params=params)
        else:
            resp = client.post(url, params=params, json=json_body or {})
        data = resp.json()

    if data.get("errcode", 0) != 0:
        errcode = data.get("errcode")
        errmsg = data.get("errmsg", "")
        # 40001/40014 = access_token 过期，清缓存重试一次
        if errcode in (40001, 40014, 42001):
            _token_cache.clear()
            raise RuntimeError(f"access_token 已过期 (errcode={errcode})，请重新登录")
        raise RuntimeError(f"微信 API 错误: errcode={errcode}, errmsg={errmsg}")

    return data


# ─── 粉丝管理 ─────────────────────────────────────────────────────

def get_follower_list(appid: str, secret: str,
                      next_openid: str = "",
                      count: int = 10000) -> dict[str, Any]:
    """获取粉丝 openid 列表（分页，每次最多 10000 个）

    返回: {total, count, next_openid, data: [openid, ...]}
    """
    token = _get_access_token(appid, secret)
    params = {"next_openid": next_openid}
    data = _api_request("GET", "/cgi-bin/user/get", token, params=params)

    openid_list = data.get("data", {}).get("openid", [])
    return {
        "total": data.get("total", 0),
        "count": data.get("count", 0),
        "next_openid": data.get("next_openid", ""),
        "data": openid_list,
    }


def get_all_follower_openids(appid: str, secret: str) -> list[str]:
    """获取全部粉丝 openid（自动分页）"""
    all_openids = []
    next_openid = ""
    while True:
        result = get_follower_list(appid, secret, next_openid=next_openid)
        all_openids.extend(result["data"])
        next_openid = result.get("next_openid", "")
        if not next_openid or result["count"] == 0:
            break
        if len(all_openids) >= result["total"]:
            break
    return all_openids


def get_follower_info(appid: str, secret: str, openid: str) -> dict[str, Any]:
    """获取单个粉丝详情（昵称/头像/地区/语言/关注时间等）"""
    token = _get_access_token(appid, secret)
    params = {"openid": openid, "lang": "zh_CN"}
    data = _api_request("GET", "/cgi-bin/user/info", token, params=params)
    return {
        "openid": data.get("openid", ""),
        "nickname": data.get("nickname", ""),
        "sex": data.get("sex", 0),  # 1=男 2=女 0=未知
        "city": data.get("city", ""),
        "province": data.get("province", ""),
        "country": data.get("country", ""),
        "headimgurl": data.get("headimgurl", ""),
        "subscribe_time": data.get("subscribe_time", 0),
        "subscribe_scene": data.get("subscribe_scene", ""),
        "unionid": data.get("unionid", ""),
        "remark": data.get("remark", ""),
        "groupid": data.get("groupid", 0),
        "subscribe": data.get("subscribe", 0),  # 1=已关注 0=已取关
    }


def batch_get_follower_info(appid: str, secret: str,
                            openid_list: list[str]) -> list[dict[str, Any]]:
    """批量获取粉丝详情（每次最多 100 个）"""
    token = _get_access_token(appid, secret)
    results = []
    # 分批，每批最多 100 个
    for i in range(0, len(openid_list), 100):
        batch = openid_list[i:i + 100]
        user_list = [{"openid": oid, "lang": "zh_CN"} for oid in batch]
        data = _api_request("POST", "/cgi-bin/user/info/batchget",
                            token, json_body={"user_list": user_list})
        for user in data.get("user_info_list", []):
            results.append({
                "openid": user.get("openid", ""),
                "nickname": user.get("nickname", ""),
                "sex": user.get("sex", 0),
                "city": user.get("city", ""),
                "province": user.get("province", ""),
                "country": user.get("country", ""),
                "headimgurl": user.get("headimgurl", ""),
                "subscribe_time": user.get("subscribe_time", 0),
                "subscribe_scene": user.get("subscribe_scene", ""),
                "unionid": user.get("unionid", ""),
                "remark": user.get("remark", ""),
                "subscribe": user.get("subscribe", 0),
            })
        if i + 100 < len(openid_list):
            time.sleep(0.5)  # 避免频控
    return results


# ─── 数据统计 ─────────────────────────────────────────────────────

def get_article_summary(appid: str, secret: str,
                        begin_date: str, end_date: str) -> list[dict]:
    """获取图文群发每日数据（getarticlesummary）

    begin_date/end_date 格式: "2024-01-01"，最大跨度 1 天
    返回: 每篇文章的阅读/分享/收藏等数据
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/datacube/getarticlesummary", token,
                        json_body={"begin_date": begin_date, "end_date": end_date})
    return [
        {
            "ref_date": item.get("ref_date", ""),
            "msgid": item.get("msgid", ""),
            "title": item.get("title", ""),
            "int_page_read_user": item.get("int_page_read_user", 0),
            "int_page_read_count": item.get("int_page_read_count", 0),
            "ori_page_read_user": item.get("ori_page_read_user", 0),
            "ori_page_read_count": item.get("ori_page_read_count", 0),
            "share_user": item.get("share_user", 0),
            "share_count": item.get("share_count", 0),
            "add_to_fav_user": item.get("add_to_fav_user", 0),
            "add_to_fav_count": item.get("add_to_fav_count", 0),
        }
        for item in data.get("list", [])
    ]


def get_article_total(appid: str, secret: str,
                      begin_date: str, end_date: str) -> list[dict]:
    """获取图文群发总数据（getarticletotal）

    最大跨度 1 天。返回群发消息的总阅读/分享数据（含多图文各篇明细）
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/datacube/getarticletotal", token,
                        json_body={"begin_date": begin_date, "end_date": end_date})
    results = []
    for item in data.get("list", []):
        details = []
        for detail in item.get("details", []):
            details.append({
                "stat_date": detail.get("stat_date", ""),
                "int_page_read_user": detail.get("int_page_read_user", 0),
                "int_page_read_count": detail.get("int_page_read_count", 0),
                "ori_page_read_user": detail.get("ori_page_read_user", 0),
                "ori_page_read_count": detail.get("ori_page_read_count", 0),
                "share_user": detail.get("share_user", 0),
                "share_count": detail.get("share_count", 0),
                "add_to_fav_user": detail.get("add_to_fav_user", 0),
            })
        results.append({
            "ref_date": item.get("ref_date", ""),
            "msgid": item.get("msgid", ""),
            "title": item.get("title", ""),
            "details": details,
        })
    return results


def get_user_summary(appid: str, secret: str,
                     begin_date: str, end_date: str) -> list[dict]:
    """获取用户分析数据（getusersummary）— 新增关注/取关/净增

    最大跨度 7 天
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/datacube/getusersummary", token,
                        json_body={"begin_date": begin_date, "end_date": end_date})
    return [
        {
            "ref_date": item.get("ref_date", ""),
            "user_source": item.get("user_source", 0),
            "new_user": item.get("new_user", 0),
            "cancel_user": item.get("cancel_user", 0),
        }
        for item in data.get("list", [])
    ]


def get_user_cumulate(appid: str, secret: str,
                      begin_date: str, end_date: str) -> list[dict]:
    """获取累计用户数据（getusercumulate）— 总关注人数

    最大跨度 7 天
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/datacube/getusercumulate", token,
                        json_body={"begin_date": begin_date, "end_date": end_date})
    return [
        {
            "ref_date": item.get("ref_date", ""),
            "cumulate_user": item.get("cumulate_user", 0),
        }
        for item in data.get("list", [])
    ]


# ─── 已发布内容（freepublish）──────────────────────────────────────

def get_freepublish_batch(appid: str, secret: str,
                          offset: int = 0,
                          count: int = 20,
                          no_content: int = 1) -> dict[str, Any]:
    """获取已发布的消息列表（freepublish/batchget）

    offset: 偏移位置；count: 1-20；no_content: 1 不返回正文（默认）
    返回: {total_count, item_count, items: [{article_id, update_time, news_items}]}
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/cgi-bin/freepublish/batchget", token,
                        json_body={
                            "offset": offset,
                            "count": min(max(count, 1), 20),
                            "no_content": no_content,
                        })
    items = []
    for item in data.get("item", []):
        content = item.get("content", {})
        news_items = []
        for ni in content.get("news_item", []):
            news_items.append({
                "title": ni.get("title", ""),
                "author": ni.get("author", ""),
                "digest": ni.get("digest", ""),
                "url": ni.get("url", ""),
                "thumb_url": ni.get("thumb_url", ""),
                "content_source_url": ni.get("content_source_url", ""),
                "is_deleted": ni.get("is_deleted", False),
            })
        items.append({
            "article_id": item.get("article_id", ""),
            "update_time": item.get("update_time", 0),
            "news_items": news_items,
        })
    return {
        "total_count": data.get("total_count", 0),
        "item_count": data.get("item_count", 0),
        "items": items,
    }


def get_freepublish_article(appid: str, secret: str, article_id: str) -> dict[str, Any]:
    """获取已发布图文详情（freepublish/getarticle）

    article_id: 发布记录 ID（batchget 返回的 article_id）
    返回: {article_id, news_items: [{title, content, digest, url, thumb_url, ...}]}
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/cgi-bin/freepublish/getarticle", token,
                        json_body={"article_id": article_id})
    news_items = []
    for ni in data.get("news_item", []):
        news_items.append({
            "title": ni.get("title", ""),
            "author": ni.get("author", ""),
            "digest": ni.get("digest", ""),
            "content": ni.get("content", ""),
            "url": ni.get("url", ""),
            "thumb_url": ni.get("thumb_url", ""),
            "content_source_url": ni.get("content_source_url", ""),
            "is_deleted": ni.get("is_deleted", False),
        })
    return {
        "article_id": article_id,
        "news_items": news_items,
    }


def get_article_total_detail(appid: str, secret: str,
                             begin_date: str, end_date: str) -> list[dict]:
    """获取发表内容详细数据（getarticletotaldetail）

    begin_date/end_date 格式 YYYY-MM-DD，仅支持查询 1 天；数据自 2025-11-01 起有效。
    返回每篇文章 msgid、title、content_url 及 detail_list 指标。
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/datacube/getarticletotaldetail", token,
                        json_body={"begin_date": begin_date, "end_date": end_date})
    results = []
    for item in data.get("list", []):
        detail_list = []
        for detail in item.get("detail_list", []):
            detail_list.append({
                "stat_date": detail.get("stat_date", ""),
                "read_user": detail.get("read_user", 0),
                "share_user": detail.get("share_user", 0),
                "like_user": detail.get("like_user", 0),
                "zaikan_user": detail.get("zaikan_user", 0),
                "comment_count": detail.get("comment_count", 0),
                "collection_user": detail.get("collection_user", 0),
            })
        results.append({
            "ref_date": item.get("ref_date", ""),
            "msgid": item.get("msgid", ""),
            "publish_type": item.get("publish_type", 0),
            "title": item.get("title", ""),
            "content_url": item.get("content_url", ""),
            "detail_list": detail_list,
        })
    return results


def get_biz_summary(appid: str, secret: str,
                    begin_date: str, end_date: str) -> list[dict]:
    """获取发表内容概况总数据（getbizsummary）

    日期范围最长 30 天；数据自 2025-11-01 起有效。
    返回账号级汇总（非单篇明细）。
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/datacube/getbizsummary", token,
                        json_body={"begin_date": begin_date, "end_date": end_date})
    results = []
    for item in data.get("list", []):
        detail = item.get("detail", {})
        results.append({
            "ref_date": item.get("ref_date", ""),
            "read_user": detail.get("read_user", 0),
            "share_user": detail.get("share_user", 0),
            "like_user": detail.get("like_user", 0),
            "zaikan_user": detail.get("zaikan_user", 0),
            "comment_count": detail.get("comment_count", 0),
            "collection_user": detail.get("collection_user", 0),
            "send_page_count": detail.get("send_page_count", 0),
        })
    return results


# ─── 素材管理 ─────────────────────────────────────────────────────

def get_material_list(appid: str, secret: str,
                      media_type: str = "news",
                      offset: int = 0,
                      count: int = 20) -> dict[str, Any]:
    """获取素材列表（material/batchget_material）

    media_type: news(图文) / image / voice / video
    count: 1-20
    """
    token = _get_access_token(appid, secret)
    data = _api_request("POST", "/cgi-bin/material/batchget_material", token,
                        json_body={"type": media_type, "offset": offset, "count": min(count, 20)})

    items = []
    for item in data.get("item", []):
        if media_type == "news":
            # 图文素材，content 是图文列表
            content = item.get("content", {})
            news_items = []
            for ni in content.get("news_item", []):
                news_items.append({
                    "title": ni.get("title", ""),
                    "author": ni.get("author", ""),
                    "digest": ni.get("digest", ""),
                    "url": ni.get("url", ""),
                    "thumb_url": ni.get("thumb_url", ""),
                    "show_cover_pic": ni.get("show_cover_pic", 0),
                })
            items.append({
                "media_id": item.get("media_id", ""),
                "update_time": item.get("update_time", 0),
                "news_items": news_items,
            })
        else:
            items.append({
                "media_id": item.get("media_id", ""),
                "name": item.get("name", ""),
                "url": item.get("url", ""),
                "update_time": item.get("update_time", 0),
            })

    return {
        "total_count": data.get("total_count", 0),
        "item_count": data.get("item_count", 0),
        "items": items,
    }


# ─── 账号信息 ─────────────────────────────────────────────────────

def get_account_info(appid: str, secret: str) -> dict[str, Any]:
    """获取公众号基本信息（需已关注用户 openid，这里用管理员 openid）

    实际上微信官方 API 没有直接获取公众号自身信息的接口，
    但可以通过 user/info 获取管理员/运营者的信息。
    这里返回 access_token 有效性验证结果。
    """
    token = _get_access_token(appid, secret)
    # 用一个简单接口验证 token 有效性
    data = _api_request("GET", "/cgi-bin/getcallbackip", token)
    return {
        "valid": True,
        "callback_ips": data.get("ip_list", []),
    }
