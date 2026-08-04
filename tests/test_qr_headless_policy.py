"""二维码服务的安全策略：所有浏览器二维码必须无头运行。"""

from app.core.qr_strategies import STRATEGIES


def test_all_qr_strategies_are_headless():
    """防止新增/修改平台时意外打开服务器可见窗口。"""
    browser_strategies = [s for s in STRATEGIES.values() if s.mode == "browser"]
    assert browser_strategies
    assert all(s.use_headless is True for s in browser_strategies)


def test_api_strategies_do_not_need_browser():
    """API 取码策略同样不能要求可见浏览器。"""
    assert all(s.use_headless is True for s in STRATEGIES.values())


def test_kuaishou_uses_creator_login_callback():
    """快手简化登录链接会返回 201796964，必须携带创作者后台回跳参数。"""
    url = STRATEGIES["kuaishou"].login_url
    assert "sid=kuaishou.web.cp.api" in url
    assert "callback=" in url
    assert "cp.kuaishou.com" in url


def test_kuaishou_front_uses_public_login_sid():
    url = STRATEGIES["kuaishou_front"].login_url
    assert "sid=kuaishou.web.api" in url
    assert "www.kuaishou.com" in url
    assert STRATEGIES["kuaishou_front"].success_detector == "cookie_exists"
    assert STRATEGIES["kuaishou_front"].success_value == "passToken"
