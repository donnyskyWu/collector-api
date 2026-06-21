"""实测 QR 扫码→登录→cookie 存储全流程

逐个平台测试，每测完一个暂停等确认。
"""
import asyncio, base64, json, sys, os, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.chdir(str(Path(__file__).resolve().parents[1]))
for v in ("ALL_PROXY","HTTP_PROXY","HTTPS_PROXY","all_proxy","http_proxy","https_proxy"):
    os.environ.pop(v, None)

from app.core.qr_manager import get_qr_manager
from app.core.qr_strategies import STRATEGIES

QR_IMG_DIR = Path("/tmp/qr_test_images")
QR_IMG_DIR.mkdir(exist_ok=True)

async def test_platform(platform: str):
    """测试单个平台的完整 QR 登录流程"""
    strat = STRATEGIES[platform]
    print(f"\n{'='*60}")
    print(f"  测试: {platform} ({strat.mode} 模式)")
    print(f"{'='*60}")

    mgr = get_qr_manager()
    await mgr.start_cleanup()

    try:
        # 1. 生成 QR
        print(f"\n[1] 生成 QR 码...")
        result = await mgr.start(platform)
        sid = result["session_id"]
        qr_b64 = result["qrcode_base64"]
        print(f"    session_id: {sid}")
        print(f"    mode: {result['mode']}")
        print(f"    qr_method: {result['qr_method']}")
        print(f"    expires_in: {result['expires_in']}s")

        # 保存 QR 图片
        img_path = QR_IMG_DIR / f"{platform}_qr.png"
        img_path.write_bytes(base64.b64decode(qr_b64))
        print(f"    QR 图片: {img_path}")

        # 2. 轮询等扫码
        print(f"\n[2] 等待扫码 ({strat.mode} 模式)...")
        print(f"    请打开 {img_path} 用对应 App 扫码")
        print(f"    超时: {result['expires_in']}s")
        start = time.time()

        last_status = ""
        while time.time() - start < 280:
            await asyncio.sleep(2)
            elapsed = int(time.time() - start)
            poll = await mgr.poll(sid)
            status = poll.get("status", "?")
            msg = poll.get("message", "")

            if status != last_status:
                print(f"    [{elapsed}s] {status}: {msg}", flush=True)
                last_status = status

            if status == "scanned":
                print(f"    ⚠️  已扫码，请在手机上确认!")
            elif status == "confirmed":
                elapsed2 = int(time.time() - start)
                print(f"\n    ✅ 登录成功! ({elapsed2}s)")
                print(f"    account_id: {poll.get('account_id', '')}")
                cred = poll.get("credential", {})
                cookie_str = cred.get("cookie", "")
                print(f"    cookie 长度: {len(cookie_str)} 字符")
                print(f"    cookie 预览: {cookie_str[:100]}...")
                ident = poll.get("identity", {})
                print(f"    identity: {json.dumps(ident, ensure_ascii=False)}")

                # 验证 Registry
                from app.core.account.registry import get_registry
                reg = get_registry()
                acct = reg.get(poll["account_id"])
                if acct:
                    saved_cred = json.loads(acct.get("credential", "{}"))
                    print(f"    Registry 验证: ✅ 已存储, status={acct['status']}")
                    print(f"    stored cookie len: {len(saved_cred.get('cookie', ''))}")

                return True, poll

            elif status == "expired":
                print(f"    ❌ QR 已过期")
                return False, poll

        print(f"    ❌ 超时")
        return False, {}

    finally:
        # 不 cancel — 让已确认的 session 保留
        pass


async def main():
    platforms_to_test = [
        ("bilibili", "打开 /tmp/qr_test_images/bilibili_qr.png，用 B站 App 扫码"),
        ("wechat_mp", "打开 /tmp/qr_test_images/wechat_mp_qr.png，用微信扫码"),
        # 下面几个浏览器模式需要 headless Playwright，但可能被反检测
        # ("kuaishou", "打开 /tmp/qr_test_images/kuaishou_qr.png，用快手 App 扫码"),
    ]

    results = {}
    for platform, hint in platforms_to_test:
        if platform not in STRATEGIES:
            print(f"跳过 {platform}: 无策略配置")
            continue

        print(f"\n\n{'#'*60}")
        print(f"# {hint}")
        print(f"{'#'*60}")

        ok, data = await test_platform(platform)
        results[platform] = {"ok": ok, "data": data}

        if platform != platforms_to_test[-1][0]:
            input(f"\n按回车测试下一个平台: {platforms_to_test[1][0]}...")

    # 汇总
    print(f"\n\n{'='*60}")
    print(f"  全流程测试结果")
    print(f"{'='*60}")
    for p, r in results.items():
        icon = "✅" if r["ok"] else "❌"
        print(f"  {icon} {p}: {'成功' if r['ok'] else '失败'}")

    # 展示 Registry 中的账号
    from app.core.account.registry import get_registry
    reg = get_registry()
    accounts = reg.list_all()
    print(f"\nRegistry 中的账号: {len(accounts)} 个")
    for a in accounts:
        print(f"  [{a['platform']}] {a['nickname']} status={a['status']} last_alive={a.get('last_alive','')[:19]}")


if __name__ == "__main__":
    asyncio.run(main())
