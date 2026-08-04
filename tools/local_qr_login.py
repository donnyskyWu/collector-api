#!/usr/bin/env python3
"""本地 QR 扫码登录 helper

开发时,如果服务部署在远端 (Docker / K8s) 而本地 Chrome 能正常打开快手/抖音,
用这个脚本在本地 Playwright 里扫码,自动提取 cookie,调 /api/v1/accounts/import-cookie。

支持平台:
  - kuaishou  (浏览器模式)
  - douyin    (浏览器模式)

Usage:
  # 扫码登录快手某账号
  python tools/local_qr_login.py kuaishou --nickname 我的快手号

  # 扫码登录抖音
  python tools/local_qr_login.py douyin --nickname 公司抖音号

  # 不自动关闭浏览器 (调试用,扫码完成后按 Enter 才退出)
  python tools/local_qr_login.py kuaishou --keep-open

  # 浏览器窗口不可见时: 保存二维码 PNG,用手机扫文件
  python tools/local_qr_login.py kuaishou --save-qr tools/qr_kuaishou.png --token xxx

  # 自定义 API 地址
  python tools/local_qr_login.py kuaishou --api http://api.example.com:8000 --token xxx

工作流程:
  1. 启动本地 Chromium (headless=False, 可见)
  2. 打开平台登录页
  3. (快手) 自动点击 "扫码登录" tab
  4. 等待用户用手机 App 扫码
  5. 检测到登录成功 (URL 跳转 / cookie 出现)
  6. 提取 cookie, 调 /api/v1/accounts/import-cookie
  7. 服务端立即探活, 失败会标 relogin_needed

为什么需要这个 helper:
  - 服务端 (尤其 Docker 部署) 的 IP 可能被快手/抖音 CDN 标记为风控 IP
  - 用户的本地 Chrome IP 通常没问题
  - 自动化提取 cookie 省去 F12 → Application → Cookies 复制粘贴
"""
from __future__ import annotations
import argparse
import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Optional

# 让脚本能 import app 包
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)


# 平台登录页 + 成功检测
PLATFORMS = {
    "kuaishou": {
        "login_url": "https://passport.kuaishou.com/pc/account/login?sid=kuaishou.cp.api",
        "pre_click_selector": ".platform-switch.platform-switch-pc",  # 切到扫码 tab
        "success": {
            "type": "url_contains",
            "value": "userId",  # 登录后 URL 包含 userId
        },
        "required_cookies": ["passToken", "userId", "kuaishou.web.cp.api_st"],
    },
    "douyin": {
        "login_url": "https://creator.douyin.com/",
        "pre_click_selector": None,
        "success": {
            "type": "url_contains",
            "value": "/creator-micro/",  # 登录后跳到创作者后台
        },
        "required_cookies": ["sessionid"],
    },
}


def extract_cookie_string(cookies: list[dict], required: list[str]) -> tuple[Optional[str], list[str]]:
    """从 Playwright cookies 列表拼出 'k=v; k2=v2' 字符串
    返回 (cookie_str, missing)
    """
    by_name = {c["name"]: c["value"] for c in cookies}
    cookie_str = "; ".join(f"{k}={v}" for k, v in by_name.items() if v)
    missing = [k for k in required if k not in by_name]
    return cookie_str if cookie_str else None, missing


def _interactive_desktop_hint() -> str | None:
    """若当前进程可能无法把浏览器窗口展示给用户,返回提示文案."""
    if sys.platform == "win32":
        session = os.environ.get("SESSIONNAME", "")
        if session and session.upper() not in ("CONSOLE", "RDP-TCP"):
            return (
                f"当前 SESSIONNAME={session!r}, 浏览器可能在不可见会话中启动。"
                "请在本地 PowerShell/CMD 交互终端运行本脚本,或使用 --save-qr 保存二维码 PNG。"
            )
        return None
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return "未检测到 DISPLAY/WAYLAND, GUI 浏览器可能不可见。请使用 --save-qr 保存二维码 PNG。"
    return None


async def _launch_browser(playwright, *, bring_to_front: bool):
    """启动可见浏览器; Windows 上 bundled Chromium 失败时回退系统 Chrome."""
    launch_args = [
        "--no-sandbox",
        "--disable-blink-features=AutomationControlled",
    ]
    if bring_to_front:
        launch_args.append("--start-maximized")

    last_err: Exception | None = None
    for channel in (None, "chrome" if sys.platform == "win32" else None):
        if channel is None and last_err is None:
            label = "Chromium (bundled)"
        elif channel == "chrome":
            label = "Google Chrome (channel=chrome)"
        else:
            continue
        try:
            kwargs = {"headless": False, "args": launch_args}
            if channel:
                kwargs["channel"] = channel
            browser = await playwright.chromium.launch(**kwargs)
            print(f"  → 已启动 {label}")
            return browser
        except Exception as e:
            last_err = e
            print(f"  ! 启动 {label} 失败: {type(e).__name__}: {e}")

    hint = (
        "请执行: playwright install chromium\n"
        "或在 Windows 上安装 Google Chrome 后重试 (脚本会自动回退 channel=chrome)。"
    )
    raise RuntimeError(f"无法启动可见浏览器。{hint}") from last_err


async def _save_qr_screenshot(page, save_qr: Path) -> Path:
    """登录页切到扫码 tab 后截屏保存二维码区域 (整页亦可)."""
    save_qr.parent.mkdir(parents=True, exist_ok=True)
    await page.screenshot(path=str(save_qr), full_page=True)
    return save_qr.resolve()


def call_import_api(api_base: str, token: str, platform: str, cookie: str, nickname: str) -> dict:
    """调 /api/v1/accounts/import-cookie 上传 cookie
    返回服务器响应 dict
    """
    import httpx
    url = f"{api_base.rstrip('/')}/api/v1/accounts/import-cookie"
    payload = {
        "platform": platform,
        "cookie": cookie,
        "nickname": nickname,
    }
    # trust_env=False: 显式不走系统代理 (SOCKS / HTTP_PROXY)
    # 避免 sandbox 环境 ALL_PROXY 干扰
    with httpx.Client(trust_env=False, timeout=30.0) as cli:
        r = cli.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
        )
    return {"status_code": r.status_code, "body": r.json()}


async def run_qr_login(platform: str, nickname: str, keep_open: bool,
                       api_base: str, token: str,
                       save_qr: Path | None = None,
                       bring_to_front: bool = False) -> int:
    from playwright.async_api import async_playwright

    if platform not in PLATFORMS:
        print(f"  ✗ 不支持的平台: {platform}. 支持: {list(PLATFORMS.keys())}")
        return 1

    cfg = PLATFORMS[platform]
    print(f"=" * 60)
    print(f"  本地 QR 登录 helper")
    print(f"  平台: {platform}")
    print(f"  登录页: {cfg['login_url']}")
    print(f"  昵称: {nickname}")
    print(f"  API: {api_base}")
    print(f"=" * 60)
    print()
    gui_hint = _interactive_desktop_hint()
    if gui_hint:
        print(f"  ⚠ {gui_hint}")
        print()
    print("  启动本地 Chromium (可见模式, headless=False)...")
    if save_qr:
        print(f"  → 将保存二维码截图到: {save_qr.resolve()}")

    async with async_playwright() as p:
        browser = await _launch_browser(p, bring_to_front=bring_to_front)
        context_kwargs = {
            "locale": "zh-CN",
            "timezone_id": "Asia/Shanghai",
        }
        if bring_to_front:
            context_kwargs["no_viewport"] = True
        else:
            context_kwargs["viewport"] = {"width": 1280, "height": 800}
        context = await browser.new_context(**context_kwargs)
        # 加 stealth 减少反爬
        try:
            from playwright_stealth import Stealth
            await Stealth().apply_stealth_async(context)
        except Exception:
            pass

        page = await context.new_page()
        print(f"  → 打开 {cfg['login_url']}")
        await page.goto(cfg["login_url"], wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2)

        # 快手需要先切到扫码登录 tab
        if cfg.get("pre_click_selector"):
            try:
                await page.locator(cfg["pre_click_selector"]).first.click()
                print(f"  → 已点击扫码登录 tab")
                await asyncio.sleep(2)
            except Exception as e:
                print(f"  ! 点击扫码 tab 失败: {e} (可能页面结构变化)")

        if save_qr:
            try:
                saved = await _save_qr_screenshot(page, save_qr)
                print()
                print(f"  二维码已保存: {saved}")
                print("  → 若看不到浏览器窗口,请打开上述 PNG 文件,用手机 App 扫码")
            except Exception as e:
                print(f"  ! 保存二维码截图失败: {type(e).__name__}: {e}")

        print()
        print("=" * 60)
        if save_qr and save_qr.exists():
            print("  请用手机 APP 扫描浏览器中的二维码 (或打开上方 PNG 文件扫码)")
        else:
            print("  请用手机 APP 扫描浏览器中的二维码")
        print("  等待登录成功 (会自动检测,无需手动操作)...")
        print("=" * 60)
        print()

        # 轮询等待登录成功
        start = time.monotonic()
        timeout_s = 180  # 3 分钟超时
        success = False

        while time.monotonic() - start < timeout_s:
            elapsed = int(time.monotonic() - start)
            print(f"  等待扫码... {elapsed}s / {timeout_s}s", end="\r")

            try:
                if cfg["success"]["type"] == "url_contains":
                    if cfg["success"]["value"] in page.url:
                        success = True
                        break
            except Exception:
                # page 可能暂时不可访问
                pass

            await asyncio.sleep(2)

        if not success:
            print(f"\n  ✗ 等待超时 ({timeout_s}s), 未检测到登录成功")
            print(f"    最终 URL: {page.url}")
            if not keep_open:
                await browser.close()
            return 2

        # 登录成功,给页面 3 秒让 cookie 完整写入
        await asyncio.sleep(3)
        print(f"\n  ✓ 登录成功! URL: {page.url}")

        # 提取 cookie
        cookies = await context.cookies()
        print(f"  → 共 {len(cookies)} 个 cookie")

        cookie_str, missing = extract_cookie_string(cookies, cfg["required_cookies"])
        if missing:
            print(f"  ✗ 缺少必填 cookie: {', '.join(missing)}")
            print(f"  完整 cookie 列表: {[c['name'] for c in cookies]}")
            if not keep_open:
                await browser.close()
            return 3

        if not cookie_str:
            print(f"  ✗ 无法拼出 cookie 字符串")
            if not keep_open:
                await browser.close()
            return 4

        print(f"  → 提取 {len(cookie_str)} 字节 cookie 字符串")

        # 调 API 上传
        print(f"  → 上传到 {api_base} ...")
        result = call_import_api(api_base, token, platform, cookie_str, nickname)
        sc = result["status_code"]
        body = result["body"]
        print(f"  → HTTP {sc}: code={body.get('code')} message={body.get('message')!r}")
        print()

        if sc == 200 and body.get("code") == 0:
            data = body["data"]
            print("=" * 60)
            print(f"  ✓ 账号已导入!")
            print(f"    account_id: {data.get('account_id')}")
            print(f"    status:     {data.get('status')}")
            print(f"    probe:      {data.get('probe', {}).get('detail', data.get('probe', ''))}")
            print("=" * 60)
            if data.get("status") == "relogin_needed":
                print()
                print("  ⚠ 探活失败,cookie 可能已过期或被平台风控。")
                print("    账号已标记为 relogin_needed,可稍后重试。")
            rc = 0
        else:
            print(f"  ✗ 上传失败: {body}")
            rc = 5

        if keep_open:
            print()
            input("  按 Enter 关闭浏览器...")
        await browser.close()
        return rc


def main():
    parser = argparse.ArgumentParser(
        description="本地 QR 扫码登录 helper — 用本地 Chrome 扫码,自动上传 cookie 到 unify-collector-api",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("platform", choices=["kuaishou", "douyin"],
                        help="目标平台")
    parser.add_argument("--nickname", default="", help="账号昵称 (便于查找)")
    parser.add_argument("--keep-open", action="store_true",
                        help="扫码完成后不自动关闭浏览器 (调试用)")
    parser.add_argument("--api", default=os.environ.get("UNIFY_API_BASE", "http://127.0.0.1:8000"),
                        help="API 服务地址 (默认 http://127.0.0.1:8000)")
    parser.add_argument("--token", default=os.environ.get("API_TOKEN", ""),
                        help="API_TOKEN (默认从环境读)")
    parser.add_argument("--save-qr", type=Path, default=None, metavar="PATH",
                        help="切到扫码 tab 后截屏保存二维码 (例: tools/qr_kuaishou.png)")
    parser.add_argument("--bring-to-front", action="store_true",
                        help="最大化浏览器窗口 (Windows 上尽量置于前台)")

    args = parser.parse_args()

    if not args.token:
        print("  ✗ 缺少 API_TOKEN, 通过 --token 或环境变量 API_TOKEN 提供")
        return 1

    try:
        save_qr = args.save_qr
        if save_qr and not save_qr.is_absolute():
            save_qr = (PROJECT_ROOT / save_qr).resolve()

        return asyncio.run(run_qr_login(
            platform=args.platform,
            nickname=args.nickname or args.platform,
            keep_open=args.keep_open,
            api_base=args.api,
            token=args.token,
            save_qr=save_qr,
            bring_to_front=args.bring_to_front,
        ))
    except KeyboardInterrupt:
        print("\n  ! 用户中断")
        return 130
    except Exception as e:
        print(f"\n  ✗ 异常: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
