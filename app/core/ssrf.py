"""SSRF 防护

校验用户传入的 URL 是否安全:
1. scheme 必须是 http/https
2. host 不在白名单内 → 拒绝
3. host 解析为 IP 时必须是公网,拒绝私网/回环/链路本地
"""
from __future__ import annotations
import ipaddress
import socket
from urllib.parse import urlparse


class SSRFError(ValueError):
    """URL 校验失败"""
    pass


def validate_public_url(
    url: str,
    allowed_hosts: list[str] | None = None,
    allowed_suffixes: list[str] | None = None,
) -> str:
    """校验 URL 是否安全。返回原 URL (供后续使用)。

    Args:
        url: 用户传入的 URL
        allowed_hosts: 精确匹配白名单 (如 ["v.kuaishou.com"])
        allowed_suffixes: 后缀匹配白名单 (如 [".kuaishou.com"])

    Raises:
        SSRFError: URL 不安全
    """
    if not url or not isinstance(url, str):
        raise SSRFError("URL 不能为空")

    try:
        p = urlparse(url.strip())
    except Exception as e:
        raise SSRFError(f"URL 解析失败: {e}")

    if p.scheme not in ("http", "https"):
        raise SSRFError(f"URL scheme 必须是 http/https,收到: {p.scheme!r}")

    host = (p.hostname or "").lower()
    if not host:
        raise SSRFError("URL 缺少 host")

    # 白名单校验
    if allowed_hosts and host in [h.lower() for h in allowed_hosts]:
        return url
    if allowed_suffixes:
        suffixes = [s.lower() for s in allowed_suffixes]
        if any(host.endswith(s) for s in suffixes):
            return url
    if allowed_hosts is None and allowed_suffixes is None:
        # 没配白名单 — 拒绝 (保守默认)
        raise SSRFError(f"未配置 host 白名单,拒绝访问 {host}")

    raise SSRFError(
        f"URL host {host!r} 不在白名单内。"
        f"allowed_hosts={allowed_hosts} allowed_suffixes={allowed_suffixes}"
    )


def _resolve_and_check_public(host: str) -> None:
    """解析 host 为 IP,检查是否公网地址。"""
    try:
        # 解析为所有 IP
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise SSRFError(f"DNS 解析失败: {host}: {e}")

    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local \
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise SSRFError(
                f"host {host!r} 解析到私网/内网 IP {ip_str},禁止访问"
            )


def validate_share_url(url: str, platform: str) -> str:
    """平台分享链接 SSRF 校验

    各平台合法 host 后缀:
    - kuaishou: kuaishou.com, v.kuaishou.com, gifshow.com
    - wechat:   mp.weixin.qq.com
    - xiaohongshu: xiaohongshu.com, xhslink.com
    """
    PLATFORM_HOSTS = {
        "kuaishou":      (None, [".kuaishou.com", ".gifshow.com", ".kskwai.com"]),
        "wechat_mp":     (None, [".weixin.qq.com", ".qq.com"]),
        "xiaohongshu":   (None, [".xiaohongshu.com", ".xhslink.com"]),
        "douyin":        (None, [".douyin.com", ".iesdouyin.com", ".byteic.com"]),
        "bilibili":      (None, [".bilibili.com"]),
    }
    allowed_hosts, allowed_suffixes = PLATFORM_HOSTS.get(platform, (None, None))

    # 先做白名单 + scheme 校验
    safe_url = validate_public_url(url, allowed_hosts, allowed_suffixes)

    # 进一步: 解析 host 为 IP,检查私网
    p = urlparse(safe_url)
    host = (p.hostname or "").lower()
    _resolve_and_check_public(host)

    return safe_url
