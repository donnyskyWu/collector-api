"""Douyin HTTP transport — requests with curl.exe fallback on Windows.

On some Windows setups (TUN VPN / Schannel routing), Python sockets get
WinError 10061 while curl/PowerShell work. curl uses Schannel and routes correctly.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any
from urllib.parse import urlencode

import requests

_CURL_STATUS_MARKER = "\n__CURL_HTTP_STATUS__:"


def _requests_get(
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, str]:
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    return resp.status_code, resp.text


def _curl_get(
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, str]:
    query = urlencode(params)
    full_url = f"{url}?{query}" if query else url
    cmd = [
        "curl.exe",
        "-sS",
        "--max-time",
        str(timeout),
        "-w",
        f"{_CURL_STATUS_MARKER}%{{http_code}}",
    ]
    for key, value in headers.items():
        cmd.extend(["-H", f"{key}: {value}"])
    cmd.append(full_url)

    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"curl 请求失败: {err or proc.returncode}")

    out = proc.stdout.decode("utf-8", errors="replace")
    if _CURL_STATUS_MARKER not in out:
        raise RuntimeError(f"curl 响应异常: {out[:200]}")
    body, status_s = out.rsplit(_CURL_STATUS_MARKER, 1)
    return int(status_s.strip()), body


def http_get_json(
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
) -> dict:
    """GET and parse JSON; prefers curl on Windows."""
    params = dict(params or {})
    headers = dict(headers or {})

    status, text = _do_get(url, params, headers, timeout)

    if status != 200:
        raise RuntimeError(f"HTTP {status}: {text[:200]}")
    if not text.strip():
        raise RuntimeError("抖音返回空响应，请检查 DOUYIN_COOKIE 是否有效或已过期")

    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        preview = text[:200].replace("\n", " ")
        raise RuntimeError(f"抖音返回非 JSON 响应: {preview}") from e


def _do_get(
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, str]:
    if sys.platform == "win32":
        try:
            return _curl_get(url, params, headers, timeout)
        except (RuntimeError, FileNotFoundError, OSError) as curl_err:
            try:
                return _requests_get(url, params, headers, timeout)
            except requests.RequestException as req_err:
                raise RuntimeError(
                    f"网络请求失败 (curl: {curl_err}; requests: {req_err})"
                ) from req_err

    try:
        return _requests_get(url, params, headers, timeout)
    except requests.RequestException as e:
        raise RuntimeError(f"网络请求失败: {e}") from e
