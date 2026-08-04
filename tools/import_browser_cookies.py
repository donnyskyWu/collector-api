#!/usr/bin/env python3
"""从 Chrome 浏览器自动提取并导入所有平台的 Cookie 到 unify-collector-api

用法:
  python3 tools/import_browser_cookies.py --api http://127.0.0.1:8000 --token xxx

支持的平台:
  抖音(douyin), 抖音搜索(douyin_front), 快手(kuaishou/kuaishou_front),
  小红书(xiaohongshu), B站(bilibili), 微信视频号(wechat_channels)
"""

import argparse
import os
import sys
from pathlib import Path

# 让脚本能 import app 包
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

PLATFORMS = [
    ("douyin", ".douyin.com", ["sessionid"]),
    ("douyin_front", ".douyin.com", ["sessionid", "sid_tt"]),
    ("kuaishou", ".kuaishou.com", ["passToken", "userId", "kuaishou.web.cp.api_st"]),
    ("kuaishou_front", ".kuaishou.com", ["kuaishou.server.webday7_st", "kwssectoken", "userId"]),
    ("xiaohongshu", ".xiaohongshu.com", ["web_session", "a1"]),
    ("bilibili", ".bilibili.com", ["bili_jct", "DedeUserID", "SESSDATA"]),
    ("wechat_channels", ".weixin.qq.com", ["sessionid"]),
]


def extract_cookies(domain: str) -> str | None:
    """从 Chrome 提取指定域名的 Cookie 字符串"""
    import browser_cookie3
    try:
        cj = browser_cookie3.chrome(domain_name=domain)
        parts = []
        for c in cj:
            if c.name and c.value:
                parts.append(f"{c.name}={c.value}")
        return "; ".join(parts) if parts else None
    except Exception as e:
        print(f"  ⚠️  提取失败: {e}")
        return None


def import_cookie(api_base: str, token: str, platform: str, cookie: str) -> dict:
    """调 API 导入 Cookie"""
    import httpx
    url = f"{api_base.rstrip('/')}/api/v1/accounts/import-cookie"
    payload = {"platform": platform, "cookie": cookie, "nickname": f"Chrome_{platform}"}
    try:
        with httpx.Client(trust_env=False, timeout=15.0) as cli:
            r = cli.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
        return {"status_code": r.status_code, "body": r.json()}
    except Exception as e:
        return {"status_code": 0, "body": {"message": str(e)}}


def main():
    parser = argparse.ArgumentParser(description="从 Chrome 自动导入各平台 Cookie")
    parser.add_argument("--api", default=os.environ.get("UNIFY_API_BASE", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.environ.get("API_TOKEN", ""))
    parser.add_argument("--platform", default="", help="只导入指定平台（留空=全部）")
    args = parser.parse_args()

    if not args.token:
        print("❌ 缺少 --token 或 API_TOKEN 环境变量")
        return 1

    results = []
    for platform, domain, required in PLATFORMS:
        if args.platform and platform != args.platform:
            continue

        print(f"\n[{platform}] 从 Chrome 提取 {domain} Cookie...")
        cookie = extract_cookies(domain)
        if not cookie:
            print(f"  ❌ 未找到 {domain} 的 Cookie")
            results.append((platform, False, "无Cookie"))
            continue

        # 检查必要字段
        missing = [k for k in required if k not in cookie]
        if missing:
            print(f"  ⚠️  缺少必要字段: {missing}，跳过导入")
            results.append((platform, False, f"缺少{missing}"))
            continue

        print(f"  提取到 {len(cookie)} 字节 Cookie (有{'/'.join(required)})")
        result = import_cookie(args.api, args.token, platform, cookie)
        sc = result["status_code"]
        body = result["body"]
        msg = body.get("message", "")
        status = body.get("data", {}).get("status", "")
        if sc == 200 and body.get("code") == 0:
            print(f"  ✅ 导入成功 status={status}")
            results.append((platform, True, status))
        else:
            print(f"  ❌ 导入失败: {msg}")
            results.append((platform, False, msg))

    print(f"\n{'='*50}")
    print("导入汇总:")
    for platform, ok, msg in results:
        print(f"  {'✅' if ok else '❌'} {platform:20s} {msg}")
    print(f"{'='*50}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
