#!/usr/bin/env python3
"""
微信视频号采集客户端 — 三端统一（Windows / macOS / Linux）

依赖：pip install requests
用法：
  python3 wechat_channels_client.py search <关键词>
  python3 wechat_channels_client.py videos <username>
  python3 wechat_channels_client.py info <oid> <nid>
  python3 wechat_channels_client.py download <oid> <nid>
  python3 wechat_channels_client.py parse-sph <分享链接>
"""

import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from typing import Optional
from urllib.parse import urlencode

import requests


# ── 配置 ──────────────────────────────────────────────────────────────
API_BASE = os.environ.get("WX_CHANNELS_API", "http://127.0.0.1:2022")
WX_DOWNLOAD_VERSION = "v260714"
BINARY_URLS = {
    "Darwin_arm64": (
        "https://github.com/ltaoo/wx_channels_download/releases/download/"
        f"{WX_DOWNLOAD_VERSION}/wx_video_download_{WX_DOWNLOAD_VERSION}_darwin_arm64.zip"
    ),
    "Darwin_x86_64": (
        "https://github.com/ltaoo/wx_channels_download/releases/download/"
        f"{WX_DOWNLOAD_VERSION}/wx_video_download_{WX_DOWNLOAD_VERSION}_darwin_x86_64.zip"
    ),
    "Linux_x86_64": (
        "https://github.com/ltaoo/wx_channels_download/releases/download/"
        f"{WX_DOWNLOAD_VERSION}/wx_video_download_{WX_DOWNLOAD_VERSION}_linux_x86_64.tar.gz"
    ),
    "Linux_aarch64": (
        "https://github.com/ltaoo/wx_channels_download/releases/download/"
        f"{WX_DOWNLOAD_VERSION}/wx_video_download_{WX_DOWNLOAD_VERSION}_linux_arm64.tar.gz"
    ),
    "Windows_AMD64": (
        "https://github.com/ltaoo/wx_channels_download/releases/download/"
        f"{WX_DOWNLOAD_VERSION}/wx_video_download_{WX_DOWNLOAD_VERSION}_windows_x86_64.zip"
    ),
}


# ── 数据模型 ─────────────────────────────────────────────────────────
@dataclass
class Contact:
    username: str
    nickname: str
    head_url: str = ""
    signature: str = ""


@dataclass
class MediaSpec:
    file_format: str = ""
    width: float = 0
    height: float = 0
    duration_ms: int = 0


@dataclass
class VideoInfo:
    object_id: str
    object_nonce_id: str
    title: str
    create_time: int
    source_url: str = ""
    download_url: str = ""
    cover_url: str = ""
    decrypt_key: str = ""
    file_size: int = 0
    duration: int = 0
    media_specs: list[MediaSpec] = None
    author_username: str = ""
    author_nickname: str = ""
    # 互动数据（需单独取）
    like_count: int = 0
    fav_count: int = 0
    forward_count: int = 0
    comment_count: int = 0


@dataclass
class FeedListResult:
    videos: list[VideoInfo]
    contact: Optional[Contact]
    feeds_count: int = 0


# ── API 客户端 ────────────────────────────────────────────────────────
class APIError(Exception):
    pass


class ChannelsClient:
    """wx_channels_download 的 HTTP API 客户端"""

    def __init__(self, base_url: str = API_BASE):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "wechat-collector/1.0"})

    def _get(self, path: str, params: dict = None) -> dict:
        url = f"{self.base_url}{path}"
        if params:
            params = {k: v for k, v in params.items() if v not in (None, "", 0)}
        resp = self.session.get(url, params=params, timeout=30)
        data = resp.json()
        # 检查 code（外层标准响应）
        code = data.get("code")
        if code not in (None, 0):
            raise APIError(f"[{code}] {data.get('msg', 'unknown error')}")
        # 检查 errCode（内层 WeChat 响应）
        inner = data.get("data") or data
        if isinstance(inner, dict):
            err = inner.get("errCode")
            if err not in (None, 0):
                raise APIError(f"[{err}] {inner.get('errMsg', '')}")
        return inner

    def _post(self, path: str, body: dict = None) -> dict:
        url = f"{self.base_url}{path}"
        resp = self.session.post(url, json=body or {}, timeout=30)
        data = resp.json()
        # 统一代码片判断（标准响应格式）
        code = data.get("code")
        if code not in (None, 0):
            raise APIError(f"[{code}] {data.get('msg', 'unknown error')}")
        inner = data.get("data") or data
        if isinstance(inner, dict):
            err = inner.get("errCode")
            if err not in (None, 0):
                raise APIError(f"[{err}] {inner.get('errMsg', '')}")
        return inner

    def status(self) -> dict:
        """检查服务状态"""
        return self._get("/api/status")

    # ── 搜索作者 ──

    def search_contacts(self, keyword: str, max_pages: int = 5) -> list[Contact]:
        """搜索视频号作者 / 账号"""
        contacts = []
        marker = ""
        for _ in range(max_pages):
            data = self._get("/api/channels/contact/search", {
                "keyword": keyword,
                "next_marker": marker,
            })
            items = data.get("infoList") or []
            for item in items:
                c = item.get("contact") or {}
                if c:
                    contacts.append(Contact(
                        username=c.get("username", ""),
                        nickname=c.get("nickname", ""),
                        head_url=c.get("headUrl", ""),
                        signature=c.get("signature", ""),
                    ))
            marker = (data.get("lastBuff") or data.get("lastBuffer") or "").strip()
            continue_flag = data.get("continueFlag")
            if not marker or str(continue_flag) == "0":
                break
        return contacts

    # ── 获取账号下所有视频 ──

    def fetch_all_videos(self, username: str, max_pages: int = 200,
                         include_stats: bool = True) -> FeedListResult:
        """获取某个作者的全部视频列表"""
        if not username.endswith("@finder"):
            username += "@finder"

        videos: list[VideoInfo] = []
        marker = ""
        contact = None
        feeds_count = 0

        for page in range(1, max_pages + 1):
            data = self._get("/api/channels/contact/feed/list", {
                "username": username,
                "next_marker": marker,
            })
            if not contact:
                c = data.get("contact") or {}
                if c:
                    contact = Contact(
                        username=c.get("username", ""),
                        nickname=c.get("nickname", ""),
                        head_url=c.get("headUrl", ""),
                        signature=c.get("signature", ""),
                    )
            if not feeds_count:
                feeds_count = data.get("feedsCount") or 0

            objects = data.get("object") or data.get("objectList") or []
            for obj in objects:
                vi = self._parse_object(obj)
                if vi:
                    videos.append(vi)

            marker = (data.get("lastBuffer") or "").strip()
            continue_flag = data.get("continueFlag")
            print(f"  第 {page} 页 → {len(objects)} 条, 累计 {len(videos)}, "
                  f"continueFlag={continue_flag}", file=sys.stderr)
            if str(continue_flag) == "0" or not marker:
                break

        result = FeedListResult(videos=videos, contact=contact, feeds_count=feeds_count)

        if include_stats and videos:
            self._batch_fetch_stats(videos)

        return result

    def _parse_object(self, obj: dict) -> Optional[VideoInfo]:
        """解析 WeChat 返回的视频对象"""
        oid = obj.get("id") or ""
        nonce = obj.get("objectNonceId") or obj.get("objectNonceID") or ""
        if not oid or not nonce:
            return None
        desc = obj.get("objectDesc") or {}
        contact = obj.get("contact") or {}
        medias = desc.get("media") or []
        media = medias[0] if medias else {}
        specs = media.get("spec") or []

        vi = VideoInfo(
            object_id=oid,
            object_nonce_id=nonce,
            title=(desc.get("description") or "")[:200],
            create_time=obj.get("createtime") or 0,
            source_url=obj.get("source_url") or "",
            download_url=media.get("url", "") + (media.get("urlToken") or ""),
            cover_url=media.get("coverUrl") or "",
            decrypt_key=media.get("decodeKey") or "",
            file_size=media.get("fileSize") or 0,
            duration=media.get("videoPlayLen") or 0,
            media_specs=[
                MediaSpec(
                    file_format=s.get("fileFormat", ""),
                    width=s.get("width", 0),
                    height=s.get("height", 0),
                    duration_ms=s.get("durationMs", 0),
                ) for s in specs
            ],
            author_username=contact.get("username", ""),
            author_nickname=contact.get("nickname", ""),
        )
        return vi

    def _batch_fetch_stats(self, videos: list[VideoInfo]):
        """批量获取互动数据（点赞/收藏/转发/评论数）"""
        total = len(videos)
        for i, v in enumerate(videos, 1):
            try:
                stats = self.fetch_comment_stats(v.object_id, v.object_nonce_id)
                v.like_count = stats.get("like_count", 0)
                v.fav_count = stats.get("fav_count", 0)
                v.forward_count = stats.get("forward_count", 0)
                v.comment_count = stats.get("comment_count", 0)
                print(f"  stats {i}/{total} like={v.like_count} fav={v.fav_count} "
                      f"share={v.forward_count} comment={v.comment_count}",
                      file=sys.stderr)
            except APIError as e:
                print(f"  stats {i}/{total} FAILED: {e}", file=sys.stderr)

    # ── 获取互动数据 ──

    def fetch_comment_stats(self, oid: str, nid: str) -> dict:
        """获取单条视频的点赞/收藏/转发/评论数"""
        data = self._get("/api/channels/feed/comment/list", {
            "oid": oid, "nid": nid,
        })
        count_info = data.get("countInfo") or {}
        return {
            "like_count": int(count_info.get("likeCount") or 0),
            "fav_count": int(count_info.get("favCount") or 0),
            "forward_count": int(count_info.get("forwardCount") or 0),
            "comment_count": int(count_info.get("commentCount") or 0),
        }

    # ── 获取视频详情的下载地址 ──

    def fetch_feed_profile(self, oid: str = "", nid: str = "",
                           url: str = "", eid: str = "") -> dict:
        """获取视频详情（含完整下载 URL）"""
        data = self._get("/api/channels/feed/profile", {
            "oid": oid, "nid": nid, "url": url, "eid": eid,
        })
        obj = data.get("object") or {}
        desc = obj.get("objectDesc") or {}
        medias = desc.get("media") or []
        media = medias[0] if medias else {}
        return {
            "download_url": media.get("url", "") + (media.get("urlToken") or ""),
            "decrypt_key": media.get("decodeKey") or "",
            "cover_url": media.get("coverUrl") or "",
            "title": (desc.get("description") or "")[:200],
            "create_time": obj.get("createtime") or 0,
        }

    # ── 创建下载任务 ──

    def create_download_task(self, oid: str, nid: str,
                             spec: str = "", cover: bool = False) -> dict:
        """创建视频号下载任务，返回 task_id"""
        body = {"oid": oid, "nid": nid, "mp3": False, "cover": cover}
        if spec:
            body["spec"] = spec
        task = self._post("/api/task/create_channels", body)
        # 尝试启动任务（部分版本自动启动，忽略失败）
        task_id = task.get("id") or ""
        if task_id:
            try:
                self._post("/api/task/start", {"id": task_id})
            except APIError:
                pass
        return task

    def wait_download(self, task_id: str, timeout: int = 300,
                      poll: float = 2.0) -> dict:
        """轮询等待下载完成"""
        deadline = time.time() + timeout
        last_status = ""
        while time.time() < deadline:
            data = self._get("/api/task/list", {
                "status": "all", "page": 1, "page_size": 1000,
            })
            tasks = data.get("list") or []
            for t in tasks:
                if str(t.get("id") or "") == task_id:
                    status = str(t.get("status") or "")
                    if status != last_status:
                        print(f"  任务状态: {status}", file=sys.stderr)
                        last_status = status
                    if status == "done":
                        return {
                            "status": "done",
                            "file_path": str(t.get("file_path") or ""),
                            "name": str(t.get("name") or ""),
                        }
                    if status == "error":
                        raise APIError(f"下载失败: {t.get('errorMsg', 'unknown')}")
                    break
            time.sleep(poll)
        raise APIError("下载超时")

    # ── 解析分享链接（单条，不需要 WebSocket）──

    def parse_sph(self, share_url: str) -> dict:
        """解析 SPH 分享链接，返回视频信息 + 下载地址"""
        data = self._get("/api/channels/parse_sph", {"url": share_url})
        feed = data.get("feedInfo") or {}
        author = data.get("authorInfo") or {}
        return {
            "title": feed.get("description", ""),
            "author": author.get("nickname", ""),
            "author_avatar": author.get("headImgUrl", ""),
            "video_url": feed.get("originVideoUrl") or feed.get("videoUrl", ""),
            "cover_url": feed.get("coverUrl", ""),
            "h264_url": (feed.get("h264VideoInfo") or {}).get("videoUrl", ""),
            "h265_url": (feed.get("h265VideoInfo") or {}).get("videoUrl", ""),
            "like_count": feed.get("likeCountFmt", "0"),
            "fav_count": feed.get("favCountFmt", "0"),
            "forward_count": feed.get("forwardCountFmt", "0"),
            "comment_count": feed.get("commentCountFmt", "0"),
            "create_time": feed.get("createtime", 0),
        }


# ── 网关管理 ──────────────────────────────────────────────────────────
def detect_platform() -> str:
    """检测当前平台标识"""
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Darwin":
        return "macOS"
    elif system == "Windows":
        return "Windows"
    elif system == "Linux":
        return "Linux"
    return system


def get_binary_download_url() -> Optional[str]:
    """获取当前平台对应的二进制下载地址"""
    system = platform.system()
    machine = platform.machine().lower()

    key = None
    if system == "Darwin":
        key = "Darwin_arm64" if machine in ("arm64", "aarch64") else "Darwin_x86_64"
    elif system == "Linux":
        if machine in ("x86_64", "amd64"):
            key = "Linux_x86_64"
        elif machine in ("arm64", "aarch64"):
            key = "Linux_aarch64"
        else:
            key = "Linux_x86_64"
    elif system == "Windows":
        key = "Windows_AMD64"

    return BINARY_URLS.get(key)


def check_api_health(base_url: str = API_BASE) -> bool:
    """检查本地 API 是否活着"""
    try:
        resp = requests.get(f"{base_url}/api/status", timeout=3)
        return resp.status_code == 200
    except Exception:
        return False


def get_wechat_path() -> Optional[str]:
    """获取微信客户端路径"""
    system = platform.system()
    if system == "Darwin":
        paths = [
            "/Applications/WeChat.app/Contents/MacOS/WeChat",
            os.path.expanduser("~/Applications/WeChat.app/Contents/MacOS/WeChat"),
        ]
        for p in paths:
            if os.path.isfile(p):
                return p
    elif system == "Windows":
        paths = [
            "C:\\Program Files (x86)\\Tencent\\WeChat\\WeChat.exe",
            "C:\\Program Files\\Tencent\\WeChat\\WeChat.exe",
            os.path.expanduser("~\\AppData\\Local\\Tencent\\WeChat\\WeChat.exe"),
        ]
        for p in paths:
            if os.path.isfile(p):
                return p
    elif system == "Linux":
        # WeChat Linux 通用路径
        paths = [
            "/opt/wechat/wechat",           # Universal 版
            "/opt/tencent/wechat/wechat",   # 旧版
            "/usr/bin/wechat",
            os.path.expanduser("~/.local/bin/wechat"),
        ]
        for p in paths:
            if os.path.isfile(p):
                return p
        # 尝试 which
        try:
            result = subprocess.run(["which", "wechat"], capture_output=True, text=True, timeout=3)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except Exception:
            pass
    return None


def ensure_gateway(binary_dir: str = "./gateway") -> str:
    """
    确保网关（wx_channels_download）正在运行。
    返回 API 基础 URL。
    """
    base_url = os.environ.get("WX_CHANNELS_API", "http://127.0.0.1:2022")

    # 先检查现有 API
    if check_api_health(base_url):
        return base_url

    print("[网关] API 未响应，尝试启动...", file=sys.stderr)

    # 检查微信是否运行
    wechat_path = get_wechat_path()
    if wechat_path and os.path.isfile(wechat_path):
        print(f"[网关] 微信路径: {wechat_path}", file=sys.stderr)
        # 不自动启动微信，让用户自己扫码登录
    else:
        print("[网关] 未找到微信客户端，请先安装并登录微信", file=sys.stderr)
        print("[网关] WeChat Linux 下载: https://linux.weixin.qq.com/", file=sys.stderr)
        print("[网关] 启动微信后再试", file=sys.stderr)
        return base_url  # 返回 base_url，让调用方决定

    return base_url


# ── CLI ──────────────────────────────────────────────────────────────
def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_status(client: ChannelsClient):
    data = client.status()
    data["platform"] = detect_platform()
    data["api_base"] = client.base_url
    print_json(data)


def cmd_search(client: ChannelsClient, keyword: str):
    contacts = client.search_contacts(keyword)
    print_json([asdict(c) for c in contacts])


def cmd_videos(client: ChannelsClient, username: str):
    result = client.fetch_all_videos(username)
    out = {
        "contact": asdict(result.contact) if result.contact else None,
        "feeds_count": result.feeds_count,
        "video_count": len(result.videos),
        "videos": [asdict(v) for v in result.videos],
    }
    print_json(out)


def cmd_info(client: ChannelsClient, oid: str, nid: str):
    stats = client.fetch_comment_stats(oid, nid)
    profile = client.fetch_feed_profile(oid=oid, nid=nid)
    print_json({**stats, **profile})


def cmd_download(client: ChannelsClient, oid: str, nid: str):
    task = client.create_download_task(oid, nid)
    task_id = task.get("id") or task.get("task_id") or ""
    if not task_id:
        print("创建任务失败:", json.dumps(task, ensure_ascii=False))
        return
    print(f"任务已创建: {task_id}", file=sys.stderr)
    result = client.wait_download(task_id)
    print_json(result)


def cmd_parse_sph(client: ChannelsClient, share_url: str):
    data = client.parse_sph(share_url)
    print_json(data)


def cmd_gateway():
    """启动网关（wx_channels_download）"""
    url = ensure_gateway()
    if url:
        print(f"API 地址: {url}")
    else:
        print("无法启动网关, 请手动启动", file=sys.stderr)
        sys.exit(1)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    command = sys.argv[1]

    # 不需要 API 的命令
    if command == "gateway":
        cmd_gateway()
        return
    if command == "detect":
        print(f"Platform: {detect_platform()}")
        print(f"WeChat: {get_wechat_path() or 'not found'}")
        print(f"API health: {check_api_health()}")
        return

    # 需要 API 的命令
    if not check_api_health():
        print("错误: wx_channels_download API 未运行", file=sys.stderr)
        print("请先启动 WeChat + 运行二进制，再试", file=sys.stderr)
        print("或设置环境变量 WX_CHANNELS_API 指向远程 API", file=sys.stderr)
        sys.exit(1)

    client = ChannelsClient()

    try:
        if command == "status":
            cmd_status(client)
        elif command == "search":
            if len(sys.argv) < 3:
                print("用法: python3 wechat_channels_client.py search <关键词>")
                sys.exit(1)
            cmd_search(client, sys.argv[2])
        elif command == "videos":
            if len(sys.argv) < 3:
                print("用法: python3 wechat_channels_client.py videos <username>")
                sys.exit(1)
            cmd_videos(client, sys.argv[2])
        elif command == "info":
            if len(sys.argv) < 4:
                print("用法: python3 wechat_channels_client.py info <oid> <nid>")
                sys.exit(1)
            cmd_info(client, sys.argv[2], sys.argv[3])
        elif command == "download":
            if len(sys.argv) < 4:
                print("用法: python3 wechat_channels_client.py download <oid> <nid>")
                sys.exit(1)
            cmd_download(client, sys.argv[2], sys.argv[3])
        elif command == "parse-sph":
            if len(sys.argv) < 3:
                print("用法: python3 wechat_channels_client.py parse-sph <分享链接>")
                sys.exit(1)
            cmd_parse_sph(client, sys.argv[2])
        else:
            print(f"未知命令: {command}")
            print(__doc__)
            sys.exit(1)
    except APIError as e:
        print(f"API 错误: {e}", file=sys.stderr)
        if "初始化客户端" in str(e):
            print("提示: 请在微信中打开视频号页面再重试", file=sys.stderr)
        sys.exit(1)
    except requests.ConnectionError as e:
        print(f"连接失败: {e}", file=sys.stderr)
        print("提示: 检查 wx_channels_download 是否正在运行", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
