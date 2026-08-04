"""微信公众号图文分析（单篇文章互动数据）采集。

网页后台「图文分析 - 单篇详情」页 `/misc/appmsganalysis?action=detailpage`
返回完整 HTML，文章互动数据以 JS 对象 `window.wx.cgiData.articleData` 内联其中，
其中 `article_data_new` 含阅读/分享/在看/点赞/评论等核心指标。

关键：该页用 PC 网页后台登录态（token+cookie）即可访问，无需手机端 appmsg_token。
仅对「自己的账号」有效。
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlencode

import curl_cffi
from curl_cffi.requests import Session as CurlSession

from .scraper import USER_AGENT, safe_text  # type: ignore[attr-defined]

_ANALYSIS_PATH = "/misc/appmsganalysis"


def _extract_json_object(html: str, key: str) -> dict[str, Any]:
    """从形如 `key: { ... }` 的 JS 片段中提取并解析 JSON 对象（花括号配平，忽略字符串内的花括号）。"""
    anchor = html.find(key + ":")
    if anchor < 0:
        anchor = html.find(key)
        if anchor < 0:
            return {}
    start = html.find("{", anchor)
    if start < 0:
        return {}
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(html)):
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                blob = html[start:i + 1]
                try:
                    parsed = json.loads(blob)
                    return parsed if isinstance(parsed, dict) else {}
                except Exception:
                    return {}
    return {}


def _extract_article_data(html: str) -> dict[str, Any]:
    """从图文分析页 HTML 提取 articleData（兼容 window.wx.cgiData 嵌套结构）。"""
    article = _extract_json_object(html, "articleData")
    if article.get("article_data_new"):
        return article

    cgi_data = _extract_json_object(html, "wx.cgiData")
    nested = cgi_data.get("articleData") if isinstance(cgi_data, dict) else None
    if isinstance(nested, dict) and nested.get("article_data_new"):
        return nested

    adn = _extract_json_object(html, "article_data_new")
    if adn:
        return {"article_data_new": adn, **article}
    return article


def _diagnose_parse_failure(html: str, msgid: str, publish_date: str) -> str:
    if "请重新登录" in html or "重新登录" in html:
        return "已保存登录态已失效，请重新扫码登录。"
    if "无权限" in html or "没有权限" in html:
        return "当前账号无图文分析权限，请使用有数据权限的管理员账号登录。"
    if len(html) < 500:
        return (
            f"图文分析页返回异常（msgid={msgid}, publish_date={publish_date}），"
            "请确认发表日期与 msgid 格式 appmsgid_itemidx 正确。"
        )
    if "wx.cgiData" not in html and "articleData" not in html:
        return "未能从图文分析页解析数据（页面结构已变更）。"
    return (
        f"未能从图文分析页解析数据（msgid={msgid}, publish_date={publish_date}；"
        "账号无权限或参数不正确）。"
    )


def _fetch_analysis_html(token: str, cookie: str, msgid: str, publish_date: str,
                         timeout: int = 25) -> str:
    params = {
        "action": "detailpage",
        "msgid": msgid,
        "publish_date": publish_date,
        "type": "int",
        "token": token,
        "lang": "zh_CN",
    }
    url = f"https://mp.weixin.qq.com{_ANALYSIS_PATH}?{urlencode(params)}"
    headers = {
        "User-Agent": USER_AGENT,
        "Cookie": cookie,
        "Referer": f"https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token={token}",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    last_err = "图文分析页请求失败"
    for attempt in range(3):
        session = None
        try:
            session = CurlSession()
            resp = session.get(url, impersonate="chrome131", headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.text
        except curl_cffi.requests.exceptions.RequestException as exc:
            last_err = f"图文分析页请求失败：{exc}"
            if attempt + 1 >= 3:
                raise RuntimeError(last_err) from exc
            time.sleep(3 + attempt * 3)
        finally:
            if session:
                session.close()
    raise RuntimeError(last_err)


def get_article_analysis(session: dict[str, str], msgid: str, publish_date: str) -> dict[str, Any]:
    """获取自己账号单篇文章的互动数据。

    参数：
      msgid: 形如 "{appmsgid}_{itemidx}"（如 publish-list 返回的 appmsgid + itemidx 拼接）。
      publish_date: 发表日期 YYYY-MM-DD。
    """
    token = safe_text(session.get("token"))
    cookie = safe_text(session.get("cookie"))
    if not token or not cookie:
        raise RuntimeError("未登录，请先完成扫码登录。")
    if not msgid:
        raise RuntimeError("缺少 msgid（格式 appmsgid_itemidx）。")

    html = _fetch_analysis_html(token, cookie, msgid, publish_date)
    if "请重新登录" in html or "重新登录" in html:
        raise RuntimeError("已保存登录态已失效，请重新扫码登录。")

    article = _extract_article_data(html)
    if not article or not article.get("article_data_new"):
        raise RuntimeError(_diagnose_parse_failure(html, msgid, publish_date))

    adn = article.get("article_data_new", {}) or {}
    subs = article.get("subs_transform", {}) or {}
    summary = _extract_json_object(html, "articleSummaryData").get("list", [])

    def _i(v):
        try:
            return int(v)
        except Exception:
            return v

    return {
        "title": safe_text(article.get("title")),
        "msgid": safe_text(article.get("msgid") or msgid),
        "publish_date": safe_text(article.get("publish_date") or publish_date),
        # 核心互动指标
        "read_count": _i(adn.get("read_pv")),          # 阅读次数
        "share_count": _i(adn.get("share_pv")),        # 分享次数
        "zaikan_count": _i(adn.get("zaikan_cnt")),     # 在看
        "like_count": _i(adn.get("like_cnt")),         # 点赞
        "comment_count": _i(adn.get("comment_cnt")),   # 评论
        "praise_money": _i(adn.get("praise_money")),   # 赞赏金额(分)
        "follow_after_read": _i(adn.get("follow_after_read_uv")),  # 读后关注
        "avg_read_time_sec": _i(adn.get("avg_article_read_time")), # 平均阅读时长(秒)
        "finished_read_ratio": adn.get("finished_read_pv_ratio"),  # 读完率
        "interaction_ratio": adn.get("interaction_ratio"),
        "listen_count": _i(adn.get("listen_pv")),      # 听文章次数
        # 送达/转化
        "send_uv": _i(subs.get("send_uv")),            # 送达人数
        "fans_share_pv": _i(subs.get("fans_share_pv")),
        "all_share_pv": _i(subs.get("all_share_pv")),
        # 按来源场景的阅读/分享明细
        "by_scene": summary,
        "raw_article_data_new": adn,
    }


def get_articles_with_stats(
    session: dict[str, str],
    begin: int = 0,
    end: int = 20,
    publish_type: str = "101_1",
    limit: int = 20,
    delay: float = 3.0,
) -> dict[str, Any]:
    """一键拉取发表记录 + 每篇互动数据。

    流程：先取发表记录列表，再对每篇调用图文分析页解析互动数据。
    微信后台有频控，逐篇请求之间默认间隔 delay 秒。
    """
    from .client import get_publish_list

    listing = get_publish_list(session, begin=begin, end=end, publish_type=publish_type)
    articles = listing.get("articles", []) or []
    if limit > 0:
        articles = articles[:limit]

    results: list[dict[str, Any]] = []
    ok_count = 0
    for i, art in enumerate(articles):
        appmsgid = str(art.get("appmsgid", "") or "")
        idx = art.get("itemidx", 1) or 1
        pub_date = (art.get("publish_time", "") or "").split(" ")[0]
        merged: dict[str, Any] = {
            "title": art.get("title", ""),
            "link": art.get("link", ""),
            "appmsgid": appmsgid,
            "itemidx": idx,
            "publish_time": art.get("publish_time", ""),
            "is_original": art.get("is_original"),
        }
        if not appmsgid or not pub_date:
            merged["stats_error"] = "缺少 appmsgid 或发表日期，跳过互动数据。"
            results.append(merged)
            continue
        try:
            stats = get_article_analysis(session, f"{appmsgid}_{idx}", pub_date)
            for k in ("read_count", "share_count", "zaikan_count", "like_count",
                      "comment_count", "praise_money", "follow_after_read",
                      "avg_read_time_sec", "finished_read_ratio", "interaction_ratio",
                      "listen_count", "send_uv"):
                merged[k] = stats.get(k)
            ok_count += 1
        except Exception as exc:  # noqa: BLE001 — 单篇失败不影响整体
            merged["stats_error"] = str(exc)
        results.append(merged)
        # 最后一篇后不再等待
        if i + 1 < len(articles):
            time.sleep(delay)

    return {
        "total_count": listing.get("total_count", 0),
        "requested": len(articles),
        "stats_ok": ok_count,
        "articles": results,
    }
