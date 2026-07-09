#!/usr/bin/env python3
"""Feasibility probe: requests vs curl.exe vs curl_cffi for Douyin / WeChat.

Compares connectivity, latency, and anti-bot signals (verify_check) on Windows.
Reads DOUYIN_COOKIE from unify-collector-api/.env via app.config (not OS env).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Prefer .env over stale shell DOUYIN_COOKIE override
os.environ.pop("DOUYIN_COOKIE", None)

from app.config import settings  # noqa: E402
from platforms.douyin.abogus import sign_params  # noqa: E402
from platforms.douyin.endpoints import (  # noqa: E402
    DOUYIN_DOMAIN,
    GENERAL_SEARCH,
    USER_PROFILE,
    USER_PROFILE_SELF,
)
from platforms.douyin.http_transport import _curl_get  # noqa: E402

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/132.0.0.0 Safari/537.36"
)
_CURL_STATUS_MARKER = "\n__CURL_HTTP_STATUS__:"
SEARCH_KEYWORD = "足球"
TIMEOUT = 20


@dataclass
class ProbeResult:
    transport: str
    target: str
    ok: bool
    status_code: int | None = None
    latency_ms: float = 0.0
    body_len: int = 0
    error: str = ""
    api_status_code: int | None = None
    search_nil_type: str = ""
    verify_check: bool = False
    video_count: int = 0
    user_nickname: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _cookie_from_settings() -> str:
    return (settings.DOUYIN_COOKIE or "").strip()


def _web_base_params(cookie: str) -> dict[str, Any]:
    import re

    def cookie_get(name: str) -> str:
        m = re.search(rf"(?:^|;\s*){re.escape(name)}=([^;]+)", cookie)
        return m.group(1).strip() if m else ""

    params: dict[str, Any] = {
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
        "pc_client_type": "1",
        "version_code": "190500",
        "version_name": "19.5.0",
        "cookie_enabled": "true",
        "screen_width": "1920",
        "screen_height": "1080",
        "browser_language": "zh-CN",
        "browser_platform": "Win32",
        "browser_name": "Chrome",
        "browser_version": "132.0.0.0",
        "browser_online": "true",
        "engine_name": "Blink",
        "engine_version": "132.0.0.0",
        "os_name": "Windows",
        "os_version": "10",
        "cpu_core_num": "16",
        "device_memory": "8",
        "platform": "PC",
    }
    ms_token = cookie_get("msToken")
    if ms_token:
        params["msToken"] = ms_token
    webid = cookie_get("webid") or cookie_get("webid_sso")
    if webid:
        params["webid"] = webid
    return params


def _build_headers(cookie: str, referer: str | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": DEFAULT_UA,
        "Referer": referer or f"{DOUYIN_DOMAIN}/",
        "Accept": "application/json, text/plain, */*",
    }
    if cookie:
        headers["Cookie"] = cookie
    return headers


def _prepare_signed_request(
    url: str,
    params: dict[str, Any],
    cookie: str,
    referer: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    merged = {**_web_base_params(cookie), **params}
    headers = _build_headers(cookie, referer)
    merged["a_bogus"] = sign_params(merged, DEFAULT_UA)
    return merged, headers


def _requests_get(
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, str]:
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    return resp.status_code, resp.text


def _curl_cffi_get(
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: int,
    impersonate: str = "chrome131",
) -> tuple[int, str]:
    from curl_cffi import requests as cffi_requests

    query = urlencode(params)
    full_url = f"{url}?{query}" if query else url
    resp = cffi_requests.get(
        full_url,
        headers=headers,
        timeout=timeout,
        impersonate=impersonate,
    )
    return resp.status_code, resp.text


def _parse_json_metrics(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not text.strip():
        return out
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return out
    if not isinstance(data, dict):
        return out

    out["api_status_code"] = data.get("status_code")
    nil_type = (data.get("search_nil_type") or "").strip()
    nil_info = data.get("search_nil_info") or {}
    if isinstance(nil_info, dict):
        nil_type = nil_type or (nil_info.get("search_nil_type") or "").strip()
    out["search_nil_type"] = nil_type
    out["verify_check"] = nil_type == "verify_check"

    videos = 0
    for block in data.get("data") or []:
        if isinstance(block, dict) and (block.get("aweme_info") or block.get("aweme")):
            videos += 1
    out["video_count"] = videos

    user = data.get("user") or {}
    if isinstance(user, dict):
        out["user_nickname"] = user.get("nickname", "")
    return out


def _run_probe(
    transport: str,
    target: str,
    url: str,
    params: dict[str, Any] | None,
    headers: dict[str, str],
    getter,
) -> ProbeResult:
    params = dict(params or {})
    t0 = time.perf_counter()
    try:
        status, text = getter(url, params, headers, TIMEOUT)
        latency = (time.perf_counter() - t0) * 1000
        metrics = _parse_json_metrics(text)
        return ProbeResult(
            transport=transport,
            target=target,
            ok=status == 200,
            status_code=status,
            latency_ms=round(latency, 1),
            body_len=len(text),
            error="" if status == 200 else text[:120].replace("\n", " "),
            api_status_code=metrics.get("api_status_code"),
            search_nil_type=metrics.get("search_nil_type", ""),
            verify_check=bool(metrics.get("verify_check")),
            video_count=int(metrics.get("video_count", 0)),
            user_nickname=metrics.get("user_nickname", ""),
        )
    except Exception as exc:
        latency = (time.perf_counter() - t0) * 1000
        return ProbeResult(
            transport=transport,
            target=target,
            ok=False,
            latency_ms=round(latency, 1),
            error=f"{type(exc).__name__}: {exc}",
        )


def _sanitize_error(msg: str) -> str:
    if not msg:
        return ""
    # Drop long URLs / tokens from persisted errors
    if len(msg) > 200:
        return msg[:200] + "…"
    return msg


def _print_table(results: list[ProbeResult]) -> None:
    headers = [
        "transport",
        "target",
        "ok",
        "http",
        "ms",
        "len",
        "api_sc",
        "nil_type",
        "verify",
        "videos",
        "nickname",
        "error",
    ]
    rows = []
    for r in results:
        rows.append(
            [
                r.transport,
                r.target,
                "Y" if r.ok else "N",
                str(r.status_code or "-"),
                f"{r.latency_ms:.0f}",
                str(r.body_len),
                str(r.api_status_code if r.api_status_code is not None else "-"),
                r.search_nil_type or "-",
                "Y" if r.verify_check else "-",
                str(r.video_count) if r.video_count else "-",
                (r.user_nickname[:12] + "…") if len(r.user_nickname) > 12 else (r.user_nickname or "-"),
                (r.error[:50] + "…") if len(r.error) > 50 else (r.error or "-"),
            ]
        )
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers)]
    line = " | ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    sep = "-+-".join("-" * widths[i] for i in range(len(headers)))
    print(line)
    print(sep)
    for row in rows:
        print(" | ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _resolve_sec_uid(cookie: str, getter) -> str:
    params, headers = _prepare_signed_request(USER_PROFILE_SELF, {}, cookie)
    status, text = getter(USER_PROFILE_SELF, params, headers, TIMEOUT)
    if status != 200:
        return ""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return ""
    return (data.get("user") or {}).get("sec_uid", "") or ""


def main() -> int:
    cookie = _cookie_from_settings()
    has_session = "sessionid=" in cookie
    print("=== curl_cffi feasibility probe ===")
    print(f"platform: {sys.platform}")
    print(f"DOUYIN_COOKIE from settings: len={len(cookie)}, has_sessionid={has_session}")
    if not cookie:
        print("WARN: DOUYIN_COOKIE empty in .env — search/profile API tests may fail")
    print()

    transports = {
        "requests": _requests_get,
        "curl.exe": _curl_get,
        "curl_cffi": _curl_cffi_get,
    }

    results: list[ProbeResult] = []

    # 1) Connectivity: www.douyin.com homepage
    home_headers = _build_headers(cookie, referer=f"{DOUYIN_DOMAIN}/")
    for name, getter in transports.items():
        results.append(
            _run_probe(name, "www.douyin.com", DOUYIN_DOMAIN, None, home_headers, getter)
        )

    # 2) Resolve sec_uid once via curl.exe (known working on Windows)
    sec_uid = _resolve_sec_uid(cookie, _curl_get) if cookie else ""
    print(f"resolved sec_uid via curl.exe: {'yes' if sec_uid else 'no'} ({sec_uid[:20]}…)" if sec_uid else "resolved sec_uid: no")
    print()

    # 3) User profile API
    if sec_uid:
        profile_params, profile_headers = _prepare_signed_request(
            USER_PROFILE, {"sec_user_id": sec_uid}, cookie
        )
        for name, getter in transports.items():
            results.append(
                _run_probe(
                    name,
                    "user/profile",
                    USER_PROFILE,
                    profile_params,
                    profile_headers,
                    getter,
                )
            )

    # 4) Search video API (verify_check hotspot)
    if cookie:
        search_ref = f"{DOUYIN_DOMAIN}/search/{quote(SEARCH_KEYWORD)}?type=general"
        search_params, search_headers = _prepare_signed_request(
            GENERAL_SEARCH,
            {
                "keyword": SEARCH_KEYWORD,
                "offset": 0,
                "count": 10,
                "search_source": "normal_search",
                "search_channel": "aweme_video_web",
            },
            cookie,
            referer=search_ref,
        )
        for name, getter in transports.items():
            results.append(
                _run_probe(
                    name,
                    "search/video",
                    GENERAL_SEARCH,
                    search_params,
                    search_headers,
                    getter,
                )
            )

    # 5) Optional: mp.weixin.qq.com connectivity (no auth)
    mp_headers = {
        "User-Agent": DEFAULT_UA,
        "Accept": "text/html,application/xhtml+xml",
    }
    for name, getter in transports.items():
        results.append(
            _run_probe(
                name,
                "mp.weixin.qq.com",
                "https://mp.weixin.qq.com/",
                None,
                mp_headers,
                getter,
            )
        )

    _print_table(results)
    print()

    out_path = ROOT / "tools" / "probe_curl_cffi_results.json"
    payload = {
        "platform": sys.platform,
        "cookie_len": len(cookie),
        "has_sessionid": has_session,
        "sec_uid_resolved": bool(sec_uid),
        "results": [
            {
                "transport": r.transport,
                "target": r.target,
                "ok": r.ok,
                "status_code": r.status_code,
                "latency_ms": r.latency_ms,
                "body_len": r.body_len,
                "api_status_code": r.api_status_code,
                "search_nil_type": r.search_nil_type,
                "verify_check": r.verify_check,
                "video_count": r.video_count,
                "user_nickname": r.user_nickname,
                "error": _sanitize_error(r.error),
            }
            for r in results
        ],
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"results written: {out_path}")
    print()

    # Summary / recommendation hints
    by_target: dict[str, list[ProbeResult]] = {}
    for r in results:
        by_target.setdefault(r.target, []).append(r)

    print("=== Summary ===")
    for target, rows in by_target.items():
        ok_transports = [r.transport for r in rows if r.ok]
        fail_transports = [r.transport for r in rows if not r.ok]
        print(f"[{target}] ok={ok_transports or 'none'} fail={fail_transports or 'none'}")
        if target == "search/video":
            for r in rows:
                flag = "verify_check" if r.verify_check else ("videos=" + str(r.video_count))
                print(f"  {r.transport}: {flag}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
