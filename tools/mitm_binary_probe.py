"""Capture selected binary HTTP bodies as base64 for protocol analysis."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime
from pathlib import Path

from mitmproxy import http


OUTPUT = Path(".tmp/wetype_binary.jsonl")
TARGET_HOST = "wetype.weixin.qq.com"


def _body(content: bytes | None) -> dict[str, object]:
    raw = content or b""
    return {
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "base64": base64.b64encode(raw).decode("ascii"),
    }


def response(flow: http.HTTPFlow) -> None:
    if flow.request.pretty_host != TARGET_HOST:
        return
    record = {
        "ts": datetime.now().astimezone().isoformat(),
        "method": flow.request.method,
        "url": flow.request.pretty_url,
        "status": flow.response.status_code if flow.response else None,
        "request_headers": {
            "content-type": flow.request.headers.get("content-type", ""),
            "user-agent": flow.request.headers.get("user-agent", ""),
        },
        "response_headers": {
            "content-type": flow.response.headers.get("content-type", "")
            if flow.response
            else ""
        },
        "request": _body(flow.request.raw_content),
        "response": _body(flow.response.raw_content if flow.response else None),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
