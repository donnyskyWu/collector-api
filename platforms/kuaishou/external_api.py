#!/usr/bin/env python3
"""
快手外部数据采集工具

对齐文档：《自媒体运营数据分析平台 — API 接口规范文档 v1.0》

接口清单：
  1. parse-url   → GET /external/kuaishou/parse-video
  2. video-download → GET /external/kuaishou/video-download
  3. user-works  → GET /external/kuaishou/user-videos
  4. search      → GET /external/kuaishou/search-video

用法：
  export KUAI_SHOU_COOKIE="kpf=PC_WEB; ..."
  python3 kuaishou_api.py parse-url "https://www.kuaishou.com/f/xxx"
  python3 kuaishou_api.py video-download "https://www.kuaishou.com/f/xxx" [sd|hd|original]
  python3 kuaishou_api.py user-works <userEid>
  python3 kuaishou_api.py search <关键词> [页码]
"""

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote
from uuid import uuid4

import httpx

try:
    from curl_cffi import requests as curlf
    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False

PC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)
APP_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/16.6 Mobile/15E148 Safari/604.1"
)
DOMAIN_WWW = "https://www.kuaishou.com"
# cookie 文件默认写到 DATA_DIR (env 可覆盖)
# 避免写源码目录 (Linux 容器只读 / pip install 后会失败)
_DEFAULT_DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data"))
COOKIE_FILE = os.environ.get(
    "KUAI_SHOU_COOKIE_FILE",
    os.path.join(_DEFAULT_DATA_DIR, "kuaishou_cookies.json"),
)


def _build_cookie_jar(cookie: str | None = None) -> httpx.Cookies:
    """构建 httpx Cookies 对象，优先级：环境变量 > 持久化文件"""
    jar = httpx.Cookies()
    env_val = cookie or os.environ.get("KUAI_SHOU_COOKIE", "")
    if env_val:
        for item in env_val.split(";"):
            item = item.strip()
            if "=" in item:
                k, v = item.split("=", 1)
                jar.set(k.strip(), v.strip(), domain=".kuaishou.com", path="/")
        return jar
    if os.path.exists(COOKIE_FILE):
        try:
            with open(COOKIE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            for c in data.get("cookies", []):
                jar.set(c["name"], c["value"], domain=c.get("domain", ".kuaishou.com"), path=c.get("path", "/"))
        except (json.JSONDecodeError, KeyError):
            pass
    return jar


def _cookie_str_to_dict(cookie_str: str) -> dict:
    """Cookie 字符串转 dict（用于 curl_cffi）"""
    cookies = {}
    for item in cookie_str.split(";"):
        item = item.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


def _has_cookie() -> bool:
    if os.environ.get("KUAI_SHOU_COOKIE", ""):
        return True
    return os.path.exists(COOKIE_FILE)

# ── 统一响应壳 ────────────────────────────────────────────


def _ok(data: dict) -> dict:
    return {
        "code": 0,
        "message": "success",
        "data": data,
        "request_id": f"req_{uuid4().hex[:12]}",
        "timestamp": int(datetime.now().timestamp() * 1000),
    }


def _err(code: int, msg: str) -> dict:
    return {
        "code": code,
        "message": msg,
        "data": None,
        "request_id": f"req_{uuid4().hex[:12]}",
        "timestamp": int(datetime.now().timestamp() * 1000),
    }


# ── 字段转换 ──────────────────────────────────────────────


def _num(v):
    """处理 "1.1万" 这类字符串数字"""
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        v = v.replace(",", "")
        if "万" in v:
            return int(float(v.replace("万", "")) * 10000)
        try:
            return int(v)
        except ValueError:
            return 0
    return 0


def _safe_get(d: dict, *keys, default=""):
    for k in keys:
        if isinstance(d, dict) and k in d:
            d = d[k]
        else:
            return default
    return d or default


def _ts_to_str(ts_ms: int) -> str:
    """毫秒时间戳 → '2026-05-14 10:00:00'"""
    if not ts_ms:
        return ""
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _extract_video_url(photo: dict) -> str:
    """从 photo 中优先提取无水印 MP4 下载地址"""
    mv = photo.get("mainMvUrls") or []
    if mv:
        return mv[0].get("url", "")
    u = photo.get("mp4Url", "")
    if u:
        return u
    pu = photo.get("photoUrls") or []
    if pu:
        first = pu[0]
        return first.get("url", "") if isinstance(first, dict) else str(first)
    mf = photo.get("manifestH265") or photo.get("manifest", {})
    ads = mf.get("adaptationSet") or []
    if ads:
        reps = ads[0].get("representation") or []
        if reps:
            return reps[0].get("url", "")
    return ""


def _to_parse_video(photo: dict) -> dict:
    """对齐文档 3.1.1 解析快手视频 的响应格式"""
    pid = photo.get("photoId") or photo.get("id", "")
    covers = photo.get("coverUrls") or []
    cover_url = covers[0].get("url", "") if covers else photo.get("coverUrl", "")
    heads = photo.get("headUrls") or []
    head_url = heads[0].get("url", "") if heads else ""
    music = photo.get("soundTrack") or photo.get("music", {})
    duration_ms = photo.get("duration", 0)

    is_atlas = photo.get("photoType") in ("VERTICAL_ATLAS", "HORIZONTAL_ATLAS")
    images = []
    if is_atlas:
        atlas = photo.get("ext_params", {}).get("atlas", {})
        cdn_list = atlas.get("cdn", [])
        if cdn_list:
            images = [f"https://{cdn_list[0]}/{p}" for p in atlas.get("list", [])]

    return {
        "photo_id": pid,
        "title": photo.get("caption", ""),
        "description": photo.get("caption", ""),
        "author": {
            "uid": photo.get("userEid", ""),
            "name": photo.get("userName", ""),
            "avatar": head_url,
        },
        "publish_time": _ts_to_str(photo.get("timestamp", 0)),
        "video_url": _extract_video_url(photo),
        "cover_url": cover_url,
        "duration": duration_ms // 1000,
        "music_title": music.get("name", ""),
        "music_url": "",
        "play_count": _num(photo.get("viewCount", 0)),
        "like_count": _num(photo.get("likeCount", 0)),
        "share_count": _num(photo.get("shareCount", 0)),
        "comment_count": _num(photo.get("commentCount", 0)),
        "collect_count": _num(
            photo.get("collectCount") or photo.get("collectionCount", 0)
        ),
        "stat_date": _today(),
        "is_atlas": is_atlas,
        "images": images,
    }


def _to_search_video(feed: dict) -> dict:
    """对齐文档 3.1.3 关键字搜索 的响应格式"""
    photo = feed.get("photo") or {}
    author = feed.get("author") or photo.get("author") or {}
    pid = photo.get("id", "")
    covers = photo.get("coverUrls") or []
    cover_url = covers[0].get("url", "") if covers else photo.get("coverUrl", "")
    duration_ms = photo.get("duration", 0)

    return {
        "photo_id": pid,
        "title": photo.get("caption", ""),
        "description": photo.get("caption", ""),
        "author_name": author.get("name", ""),
        "author_id": author.get("id", ""),
        "publish_time": _ts_to_str(photo.get("timestamp", 0)),
        "video_url": _extract_video_url(photo),
        "cover_url": cover_url,
        "duration": duration_ms // 1000,
        "like_count": _num(photo.get("likeCount", 0)),
        "comment_count": _num(photo.get("commentCount", 0)),
    }


def _to_search_user(feed: dict) -> dict:
    """对齐新版 REST search/user 响应格式"""
    return {
        "user_id": feed.get("user_id", ""),
        "user_name": feed.get("user_name", ""),
        "headurl": feed.get("headurl", ""),
        "is_following": bool(feed.get("isFollowing", False)),
        "user_text": feed.get("user_text", ""),
        "living": feed.get("livingInfo", {}).get("living", False) if isinstance(feed.get("livingInfo"), dict) else False,
        "verified_detail": feed.get("verifiedDetail", ""),
    }


def _to_user_video(feed: dict) -> dict:
    """对齐文档 3.1.4 获取快手用户作品列表 的响应格式"""
    photo = feed.get("photo") or {}
    author = feed.get("author") or {}
    pid = photo.get("id", "")
    covers = photo.get("coverUrls") or []
    cover_url = covers[0].get("url", "") if covers else photo.get("coverUrl", "")
    duration_ms = photo.get("duration", 0)

    return {
        "photo_id": pid,
        "title": photo.get("caption", ""),
        "description": photo.get("caption", ""),
        "author_name": author.get("name", ""),
        "author_id": author.get("id", ""),
        "publish_time": _ts_to_str(photo.get("timestamp", 0)),
        "video_url": _extract_video_url(photo),
        "cover_url": cover_url,
        "duration": duration_ms // 1000,
        "play_count": _num(photo.get("viewCount", 0)),
        "like_count": _num(photo.get("likeCount", 0)),
        "comment_count": _num(photo.get("commentCount", 0)),
    }


# ── 1. parse-url ──────────────────────────────────────────
# 对应: GET /external/kuaishou/parse-video


async def parse_from_share_url(share_url: str) -> dict:
    # P0-7: SSRF 校验 — host 白名单 + 私网 IP 拒绝
    try:
        from app.core.ssrf import validate_share_url
        share_url = validate_share_url(share_url, "kuaishou")
    except Exception as e:
        return _err(40004, f"URL 校验失败: {e}")

    async with httpx.AsyncClient(follow_redirects=False, timeout=15) as client:
        r1 = await client.get(
            share_url,
            headers={"User-Agent": APP_UA, "Referer": "https://v.kuaishou.com/"},
        )
        loc = r1.headers.get("location", "")
        if not loc:
            return _err(40004, "无法从分享链接获取重定向地址")
        if not loc.startswith("http"):
            loc = f"{DOMAIN_WWW}{loc}"

    async with httpx.AsyncClient(follow_redirects=False, timeout=15) as client:
        # P0-7: 二次请求 location 也必须校验,防 redirect 到外网/内网
        try:
            from app.core.ssrf import validate_share_url
            loc = validate_share_url(loc, "kuaishou")
        except Exception as e:
            return _err(40004, f"redirect URL 校验失败: {e}")
        r2 = await client.get(
            loc,
            headers={"User-Agent": APP_UA, "Referer": "https://v.kuaishou.com/"},
        )

    m = re.search(r"window\.INIT_STATE\s*=\s*(.*?)</script>", r2.text)
    if not m:
        return _err(40006, "HTML 中未找到 INIT_STATE")
    try:
        data = json.loads(m.group(1).strip())
    except json.JSONDecodeError:
        return _err(40006, "INIT_STATE JSON 解析失败")

    for v in data.values():
        if isinstance(v, dict) and v.get("result") == 1 and "photo" in v:
            return _ok(_to_parse_video(v["photo"]))
    return _err(40004, "INIT_STATE 中未找到有效的 photo 数据")


# ── 2. user-works ─────────────────────────────────────────
# 对应: GET /external/kuaishou/user-videos


def _user_works_sync(
    user_id: str, cursor: str, max_pages: int, cookie_str: str
) -> dict:
    """同步函数: POST /rest/v/profile/feed (curl_cffi chrome131 impersonate)"""
    if not HAS_CURL_CFFI:
        raise RuntimeError("需要 curl_cffi 支持")

    h = {
        "User-Agent": PC_UA, "Content-Type": "application/json",
        "Accept": "application/json", "Accept-Language": "zh-CN,zh;q=0.9",
        "Origin": DOMAIN_WWW,
        "Referer": f"{DOMAIN_WWW}/new-reco?source=NewReco",
    }

    s = curlf.Session()
    if cookie_str:
        for k, v in _cookie_str_to_dict(cookie_str).items():
            s.cookies.set(k, v, domain=".kuaishou.com")

    all_videos = []
    for _ in range(max_pages):
        r = s.post(
            f"{DOMAIN_WWW}/rest/v/profile/feed", headers=h,
            json={"user_id": user_id, "pcursor": cursor, "page": "profile"},
            impersonate="chrome131", timeout=15,
        )
        data = r.json()
        if data.get("result") != 1:
            raise RuntimeError(f"API 返回 result={data.get('result')}")
        feeds = data.get("feeds", [])
        if not feeds:
            break
        for f in feeds:
            all_videos.append(_to_user_video(f))
        cursor = data.get("pcursor", "")
        if not cursor or cursor == "no_more":
            break
        time.sleep(0.5)

    return {
        "total": len(all_videos),
        "cursor": cursor,
        "videos": all_videos,
    }


async def get_user_works(
    user_id: str, cursor: str = "", max_pages: int = 5, cookie: str | None = None
) -> dict:
    cookie_str = cookie or ""
    if not cookie_str and not _has_cookie():
        return _err(40002, "需要设置 KUAI_SHOU_COOKIE 环境变量 或 配置 kuaishou_cookies.json")

    try:
        import asyncio
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(
            None, _user_works_sync, user_id, cursor, max_pages, cookie_str,
        )
        return _ok(data)
    except RuntimeError as e:
        return _err(40006, str(e))


# ── 3. search (新 REST + 旧 GraphQL 兜底) ─────────────────
# 对应: GET /external/kuaishou/search-video

# 新版 POST /rest/v/search/feed 需要 curl_cffi 模拟浏览器 TLS 指纹
# 如不可用则降级到 GraphQL（httpx）


def _pcursor_from_page(page: str) -> str:
    """将旧版 page 参数转为新版 pcursor"""
    # page="1" / "search" / "" → 首次请求
    # 其他 → 游标续传
    return "" if page in ("", "1", "search") else page


def _build_new_search_headers(keyword: str) -> dict:
    return {
        "User-Agent": PC_UA,
        "Content-Type": "application/json;charset=UTF-8",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Origin": DOMAIN_WWW,
        "Referer": f"{DOMAIN_WWW}/search/{quote(keyword, safe='')}",
    }


def _new_search_sync(keyword: str, cookie_str: str, pcursor: str) -> dict | None:
    """同步函数: POST /rest/v/search/feed (新 REST, curl_cffi)"""
    if not HAS_CURL_CFFI:
        return None

    headers = _build_new_search_headers(keyword)
    body = {"keyword": keyword, "page": "search", "webPageArea": "", "pcursor": pcursor}

    s = curlf.Session()
    if cookie_str:
        for k, v in _cookie_str_to_dict(cookie_str).items():
            s.cookies.set(k, v, domain=".kuaishou.com")

    r = s.post(
        f"{DOMAIN_WWW}/rest/v/search/feed",
        headers=headers, json=body, impersonate="chrome131", timeout=15,
    )
    data = r.json()
    result = data.get("result")
    if result == 1:
        feeds = data.get("feeds", [])
        return {
            "total": len(feeds),
            "cursor": data.get("pcursor", ""),
            "searchSessionId": data.get("searchSessionId", ""),
            "videos": [_to_search_video(f) for f in feeds],
        }
    if result == 400002:
        raise RuntimeError("触发验证码限制")
    if result == 50:
        raise RuntimeError("sig4验证失败")
    if result == 2:
        raise RuntimeError("登录态失效")
    raise RuntimeError(f"新版搜索返回 result={result}")


def _old_search_sync(keyword: str, cookie_str: str, pg: str) -> dict:
    """同步函数: GraphQL visionSearchPhoto (旧版, curl_cffi)"""
    headers = _build_new_search_headers(keyword)
    gql = """
    query Search($kw: String!, $pg: String!) {
      visionSearchPhoto(keyword: $kw, page: $pg) {
        result
        feeds {
          author { id name }
          photo {
            __typename
            ... on PhotoEntity { id caption viewCount likeCount coverUrl photoUrls { url } timestamp duration }
            ... on recoPhotoEntity { id caption viewCount likeCount coverUrl }
          }
        }
        pcursor
      }
    }
    """
    body = {"query": gql, "variables": {"kw": keyword, "pg": pg}}

    if HAS_CURL_CFFI:
        s = curlf.Session()
        if cookie_str:
            for k, v in _cookie_str_to_dict(cookie_str).items():
                s.cookies.set(k, v, domain=".kuaishou.com")
        r = s.post(f"{DOMAIN_WWW}/graphql", headers=headers, json=body, impersonate="chrome131", timeout=15)
    else:
        import httpx
        jar = httpx.Cookies()
        for k, v in _cookie_str_to_dict(cookie_str).items():
            jar.set(k, v, domain=".kuaishou.com", path="/")
        r = httpx.post(f"{DOMAIN_WWW}/graphql", headers=headers, json=body, cookies=jar, timeout=15)

    data = r.json()
    if "errors" in data:
        raise RuntimeError(data["errors"][0].get("message", str(data["errors"][0])))

    raw = data.get("data", {}).get("visionSearchPhoto", {})
    result = raw.get("result")
    if result not in (1, "1"):
        raise RuntimeError(f"GraphQL 搜索受限 (result={result})")

    feeds = raw.get("feeds", [])
    cursor = raw.get("pcursor", "") or ""
    return {
        "total": len(feeds),
        "cursor": cursor,
        "searchSessionId": "",
        "videos": [_to_search_video(f) for f in feeds],
    }


async def search(keyword: str, page: str = "search", cookie: str | None = None,
                 pcursor: str = "") -> dict:
    """
    快手搜索（双层降级）
    第1层: POST /rest/v/search/feed (新 REST, curl_cffi chrome131 impersonate)
    第2层: GraphQL visionSearchPhoto (旧版, curl_cffi / httpx)
    """
    # 兼容旧版 page 参数
    resolved_cursor = pcursor or _pcursor_from_page(page)
    cookie_str = cookie or ""

    # 第1层: 新版 REST
    if HAS_CURL_CFFI:
        try:
            import asyncio
            loop = asyncio.get_running_loop()
            data = await loop.run_in_executor(
                None, _new_search_sync, keyword, cookie_str, resolved_cursor,
            )
            if data is not None:
                return _ok(data)
        except RuntimeError as e:
            err_msg = str(e)
            # 只有在 sig4 失败时才走 GraphQL 兜底
            if "sig4" not in err_msg:
                return _err(40006, err_msg)

    # 第2层: 旧版 GraphQL
    try:
        import asyncio
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(
            None, _old_search_sync, keyword, cookie_str,
            resolved_cursor or "1",
        )
        return _ok(data)
    except RuntimeError as e:
        return _err(40006, f"搜索失败(兜底): {e}")


# ── 3b. search-user (新 REST) ────────────────────────────


def _new_search_user_sync(keyword: str, cookie_str: str, pcursor: str) -> dict:
    """同步函数: POST /rest/v/search/user"""
    if not HAS_CURL_CFFI:
        raise RuntimeError("需要 curl_cffi 支持")

    headers = _build_new_search_headers(keyword)
    body = {"keyword": keyword, "pcursor": pcursor, "searchSessionId": ""}

    s = curlf.Session()
    if cookie_str:
        for k, v in _cookie_str_to_dict(cookie_str).items():
            s.cookies.set(k, v, domain=".kuaishou.com")

    r = s.post(
        f"{DOMAIN_WWW}/rest/v/search/user",
        headers=headers, json=body, impersonate="chrome131", timeout=15,
    )
    data = r.json()
    result = data.get("result")
    if result == 1:
        users = data.get("users", [])
        return {
            "total": len(users),
            "cursor": data.get("pcursor", ""),
            "searchSessionId": data.get("searchSessionId", ""),
            "users": [_to_search_user(u) for u in users],
        }
    if result == 400002:
        raise RuntimeError("触发验证码限制")
    if result == 2:
        raise RuntimeError("登录态失效")
    raise RuntimeError(f"search/user 返回 result={result}")


async def search_user(keyword: str, cookie: str | None = None, pcursor: str = "") -> dict:
    """搜索快手用户（只走新版 REST）"""
    if not HAS_CURL_CFFI:
        return _err(40006, "需要 curl_cffi 支持用户搜索")

    try:
        import asyncio
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(
            None, _new_search_user_sync, keyword, cookie or "", pcursor,
        )
        return _ok(data)
    except RuntimeError as e:
        return _err(40006, f"用户搜索失败: {e}")


# ── 4. video-download ─────────────────────────────────────
# 对应: GET /external/kuaishou/video-download


async def _get_file_size(url: str) -> int:
    """通过 HEAD 请求获取文件大小（字节）"""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.head(url, headers={"User-Agent": PC_UA})
            if r.status_code == 200:
                return int(r.headers.get("Content-Length", 0))
    except Exception:
        pass
    return 0


async def video_download(video_url: str, quality: str = "hd") -> dict:
    """
    获取无水印视频下载地址（独立端点）。
    对齐文档 3.2.2 格式。
    """
    if not video_url:
        return _err(40001, "参数错误: video_url 不能为空")

    if quality not in ("sd", "hd", "original"):
        return _err(40001, "参数错误: quality 必须是 sd/hd/original")

    parsed = await parse_from_share_url(video_url)
    if parsed["code"] != 0:
        return parsed

    photo = parsed["data"]
    if not photo.get("video_url"):
        return _err(40004, "未找到视频下载地址")

    download_url = photo["video_url"]
    file_size = await _get_file_size(download_url)
    duration = photo.get("duration", 0)
    photo_id = photo.get("photo_id", "")
    expires_at = datetime.fromtimestamp(
        datetime.now().timestamp() + 3600,
        tz=timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _ok({
        "photo_id": photo_id,
        "download_url": download_url,
        "download_url_hd": download_url,
        "file_size": file_size,
        "duration": duration,
        "resolution": "",
        "format": "mp4",
        "expires_at": expires_at,
    })


# ── CLI ───────────────────────────────────────────────────


def _main():
    if not _has_cookie():
        print("⚠️  未设置 KUAI_SHOU_COOKIE 且无 kuaishou_cookies.json，search 和 user-works 将不可用\n")

    if len(sys.argv) < 3:
        print("用法:")
        print("  python3 kuaishou_api.py parse-url <分享链接>")
        print("  python3 kuaishou_api.py video-download <分享链接> [sd|hd|original]")
        print("  python3 kuaishou_api.py user-works <userEid>")
        print("  python3 kuaishou_api.py search <关键词> [页码]")
        sys.exit(1)

    cmd = sys.argv[1]
    match cmd:
        case "parse-url":
            result = asyncio.run(parse_from_share_url(sys.argv[2]))
        case "video-download":
            q = sys.argv[3] if len(sys.argv) > 3 else "hd"
            result = asyncio.run(video_download(sys.argv[2], q))
        case "user-works":
            result = asyncio.run(get_user_works(sys.argv[2]))
        case "search":
            page = sys.argv[3] if len(sys.argv) > 3 else "1"
            result = asyncio.run(search(sys.argv[2], page))
        case _:
            print(f"未知命令: {cmd}")
            sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _main()
