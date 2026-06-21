"""微信公众号粉丝（用户管理）数据采集。

微信网页后台「用户管理」页 `/cgi-bin/user_tag?action=get_all_data` 返回的是
完整 HTML 页面，粉丝数据以 JS 对象 `wx.cgiData` 内联其中。本模块负责拉取该页
并从 `wx.cgiData` 中解析出粉丝列表、分组与总数。

限制：
- 该页仅返回首批用户（约 20 条）+ 总数 `total_user_num`。需要全量列表时
  微信通过前端 XHR 增量加载，本实现先覆盖「总数 + 首批」场景。
- 仅对「自己的账号」有效（用自己登录态访问自己的用户管理页）。
- 阅读/点赞等互动数据无法通过该网页后台通道获取（需手机端 appmsg_token）。
"""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import urlencode

import curl_cffi
from curl_cffi.requests import Session as CurlSession

from .scraper import USER_AGENT, safe_text  # type: ignore[attr-defined]

_USER_TAG_PATH = "/cgi-bin/user_tag"

# 单个用户对象字段提取（字段顺序在页面中稳定）
_USER_FIELD_RE = {
    "openid": re.compile(r'\bid\s*:\s*"([^"]*)"'),
    "nick_name": re.compile(r'\bnick_name\s*:\s*"([^"]*)"'),
    "remark_name": re.compile(r'\bremark_name\s*:\s*"([^"]*)"'),
    "create_time": re.compile(r'\bcreate_time\s*:\s*"([^"]*)"'),
    "user_head_img": re.compile(r'\buser_head_img\s*:\s*"([^"]*)"'),
    "union_id": re.compile(r'\bidentity_open_id\s*:\s*"([^"]*)"'),
}
_USER_LIST_RE = re.compile(r"user_list\s*:\s*\[(.*?)\]\s*,\s*total_user_num", re.DOTALL)
_TOTAL_RE = re.compile(r'total_user_num\s*:\s*"?(\d+)"?')
_GROUP_BLOCK_RE = re.compile(r"group_list\s*:\s*\[(.*?)\]\s*,\s*user_list", re.DOTALL)
_GROUP_ITEM_RE = re.compile(
    r'name\s*:\s*"([^"]*)"\s*,\s*cnt\s*:\s*"?(\d+)"?\s*\*?\s*1?\s*,\s*create_time\s*:\s*"?(\d*)"?\s*\*?\s*1?\s*,\s*id\s*:\s*"(\d+)"',
    re.DOTALL,
)


def _fetch_user_manage_html(token: str, cookie: str, timeout: int = 20) -> str:
    """拉取用户管理页 HTML。"""
    params = {"action": "get_all_data", "lang": "zh_CN", "token": token}
    url = f"https://mp.weixin.qq.com{_USER_TAG_PATH}?{urlencode(params)}"
    headers = {
        "User-Agent": USER_AGENT,
        "Cookie": cookie,
        "Referer": f"https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token={token}",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    last_err = "用户管理页请求失败"
    for attempt in range(3):
        session = None
        try:
            session = CurlSession()
            resp = session.get(url, impersonate="chrome131", headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.text
        except curl_cffi.requests.exceptions.RequestException as exc:
            last_err = f"用户管理页请求失败：{exc}"
            if attempt + 1 >= 3:
                raise RuntimeError(last_err) from exc
            time.sleep(3 + attempt * 3)
        finally:
            if session:
                session.close()
    raise RuntimeError(last_err)


def _parse_users(html: str) -> list[dict[str, Any]]:
    m = _USER_LIST_RE.search(html)
    if not m:
        return []
    block = m.group(1)
    # 按对象边界切分（每个用户对象以 } 结束）
    users: list[dict[str, Any]] = []
    for chunk in re.split(r"\}\s*,\s*\{", block):
        if "nick_name" not in chunk and "\\bid" not in chunk and "id" not in chunk:
            continue
        rec: dict[str, Any] = {}
        for field, rx in _USER_FIELD_RE.items():
            mm = rx.search(chunk)
            rec[field] = mm.group(1) if mm else ""
        if not rec.get("openid"):
            continue
        ct = rec.get("create_time") or ""
        rec["subscribe_time"] = (
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(ct)))
            if ct.isdigit() and int(ct) > 0
            else ""
        )
        users.append(rec)
    return users


def _parse_groups(html: str) -> list[dict[str, Any]]:
    m = _GROUP_BLOCK_RE.search(html)
    if not m:
        return []
    groups = []
    for name, cnt, _ct, gid in _GROUP_ITEM_RE.findall(m.group(1)):
        groups.append({"id": gid, "name": safe_text(name), "count": int(cnt or 0)})
    return groups


def _check_logged_in(html: str) -> None:
    """非登录态时该页会跳转/返回登录页，做个基础校验。"""
    if "wx.cgiData" not in html and "user_list" not in html:
        if "登录" in html or "login" in html.lower():
            raise RuntimeError("已保存登录态已失效，请重新扫码登录。")
        raise RuntimeError("用户管理页未返回粉丝数据（账号可能无权限或页面结构变更）。")


def get_follower_data(session: dict[str, str]) -> dict[str, Any]:
    """获取自己账号的粉丝总数 + 分组 + 首批粉丝列表。"""
    token = safe_text(session.get("token"))
    cookie = safe_text(session.get("cookie"))
    if not token or not cookie:
        raise RuntimeError("未登录，请先完成扫码登录。")

    html = _fetch_user_manage_html(token, cookie)
    _check_logged_in(html)

    total_m = _TOTAL_RE.search(html)
    total = int(total_m.group(1)) if total_m else 0
    users = _parse_users(html)
    groups = _parse_groups(html)

    return {
        "total_followers": total,
        "returned": len(users),
        "groups": groups,
        "followers": users,
        "_note": (
            "微信网页后台仅内联返回首批粉丝（约20条）与总数；"
            "全量需前端增量加载，当前实现覆盖总数+首批。"
            if total > len(users)
            else ""
        ),
    }
