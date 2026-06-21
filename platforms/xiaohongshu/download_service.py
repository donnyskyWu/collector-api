"""下载业务逻辑：无水印图片/视频下载。

修复：弃用 __NEXT_DATA__ DOM 解析，改由 XHS API（feed）获取媒体链接。
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import httpx

from .config import XHS_DOWNLOAD_DIR
from .browser import browser_manager
from .client import XHSClient


async def get_download_links(note_url: str) -> dict:
    """获取笔记的无水印下载链接（不实际下载）。

    通过 XHS feed API 获取笔记详情，从中提取图片/视频直链。
    不再依赖 __NEXT_DATA__ DOM 解析。

    Returns:
        {"files": [{"url": str, "filename": str, "type": "image"|"video"}]}
    """
    # P0-7: SSRF 校验 (host 白名单 + 私网 IP 拒绝)
    try:
        from app.core.ssrf import validate_share_url
        note_url = validate_share_url(note_url, "xiaohongshu")
    except Exception as e:
        return {"files": [], "_error": f"URL 校验失败: {e}"}

    # 提取 note_id + xsec_token
    note_id, xsec_token = _extract_note_params(note_url)
    if not note_id:
        return {"files": []}

    # 通过 feed API 获取笔记详情
    detail = await _fetch_note_detail(note_id, xsec_token)
    if not detail:
        return {"files": []}

    files = []

    # 图片
    for i, img_url in enumerate(detail.get("images", [])):
        # 转换为无水印链接
        clean_url = _clean_image_url(img_url)
        files.append({
            "url": clean_url or img_url,
            "filename": f"{note_id}_{i+1}.{_guess_ext(clean_url or img_url, 'jpg')}",
            "type": "image",
        })

    # 视频
    video_url = detail.get("video_url")
    if video_url:
        files.append({
            "url": video_url,
            "filename": f"{note_id}_video.{_guess_ext(video_url, 'mp4')}",
            "type": "video",
        })

    return {"files": files}


async def download_media(note_url: str, save_dir: str | None = None) -> dict:
    """下载无水印媒体文件到本地。

    Returns:
        {"files": [{"path": str, "filename": str, "type": str}]}
    """
    save_path = Path(save_dir or XHS_DOWNLOAD_DIR)
    save_path.mkdir(parents=True, exist_ok=True)

    links = await get_download_links(note_url)
    downloaded = []

    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        tasks = []
        for file_info in links["files"]:
            filename = file_info["filename"]
            dest = save_path / filename
            tasks.append(_download_file(client, file_info["url"], dest))

        results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                continue
            downloaded.append({
                "path": str(result),
                "filename": result.name,
                "type": links["files"][i]["type"],
            })

    return {"files": downloaded}


async def _fetch_note_detail(note_id: str, xsec_token: str) -> dict | None:
    """通过 XHS feed API 获取笔记详情。"""
    try:
        client = XHSClient(browser_manager)
        return await client.get_note_detail(note_id, xsec_token)
    except Exception:
        return None


async def _download_file(client: httpx.AsyncClient, url: str, dest: Path) -> Path:
    """下载单个文件。"""
    response = await client.get(url, headers=_media_headers())
    response.raise_for_status()
    dest.write_bytes(response.content)
    return dest


def _extract_note_params(url: str) -> tuple[str | None, str]:
    """从 URL 提取 note_id 和 xsec_token。"""
    import urllib.parse
    parsed = urllib.parse.urlparse(url)
    params = urllib.parse.parse_qs(parsed.query)

    # 提取 note_id
    match = re.search(r"explore/([^?&/]+)", url)
    if not match:
        match = re.search(r"discovery/item/([^?&/]+)", url)
    note_id = match.group(1) if match else None

    # 提取 xsec_token
    xsec_token = params.get("xsec_token", [""])[0]

    return note_id, xsec_token


def _clean_image_url(url: str) -> str | None:
    """将小红书图片 URL 转换为无水印直链。

    参考 Spider_XHS 的 get_note_no_water_img 实现：
    - notes_pre_post/ → ci.xiaohongshu.com JPEG 直链
    - spectrum/ → ci.xiaohongshu.com 直链
    - 其他 → ci.xiaohongshu.com 直链
    """
    if not url:
        return None

    try:
        if "notes_pre_post/" in url:
            token = (
                "notes_pre_post/"
                + url.split("notes_pre_post/", 1)[1].split("!", 1)[0].split("?", 1)[0]
            )
            return f"https://ci.xiaohongshu.com/{token}?imageView2/format/jpeg"
        elif "spectrum" in url:
            token = "/".join(url.split("/")[-2:]).split("!", 1)[0].split("?", 1)[0]
            return f"https://ci.xiaohongshu.com/{token}?imageView2/format/jpeg"
        elif ".jpg" in url:
            token = "/".join(url.split("/")[-3:]).split("!", 1)[0].split("?", 1)[0]
            return f"https://ci.xiaohongshu.com/{token}?imageView2/format/jpeg"
        else:
            token = url.split("/")[-1].split("!", 1)[0].split("?", 1)[0]
            return f"https://ci.xiaohongshu.com/{token}?imageView2/format/jpeg"
    except Exception:
        return None


def _guess_ext(url: str, default: str = "jpg") -> str:
    """从 URL 猜测文件扩展名。"""
    match = re.search(r"\.(\w+)(?:\?|$)", url)
    return match.group(1).lower() if match else default


def _media_headers() -> dict:
    return {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.xiaohongshu.com/",
    }
