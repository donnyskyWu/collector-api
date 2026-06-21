"""
微信公众号 API 完整调用测试脚本
=================================

使用前准备:
1. 确保服务已启动: python -m uvicorn app.main:app --reload --port 8000
2. 配置 .env 中的 API_TOKEN (本脚本默认使用 test-key-2026)
3. 准备微信公众号后台的 Cookie 和 Token (从浏览器 F12 获取)

获取 Cookie/Token 方法:
1. 打开 https://mp.weixin.qq.com 并登录
2. F12 → Network → 刷新页面
3. 找任意请求 → Headers:
   - Cookie: 完整复制 cookie 字符串
   - URL 中的 token=xxx 参数即为 X-WeChat-Token
"""

import requests
import json
import time
import sys
from typing import Optional

# Windows 控制台 UTF-8 输出
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ============ 配置 ============
BASE_URL = "http://localhost:8000"
API_TOKEN = "test-key-2026"  # 与 .env 中的 API_TOKEN 一致

# 微信公众号 Cookie 和 Token (从浏览器获取后填入)
WECHAT_MP_COOKIE = "appmsglist_action_3009828870=card; _qimei_uuid42=1a60c112c2c1005ef4fa920150c1899e7940f8e1f7; _qimei_fingerprint=28412ffcd07c04d94b27f2db73753e77; _qimei_i_3=62f372d79c0b03899796fd62598374e4a5bdf0f3440d0483e58a205026c2246a343266943a89e281abae; _qimei_h38=0800b9b4f4fa920150c1899e02000004c1a60c; _qimei_i_1=40fa46829d5a5089c8c5fa665fd222e9f5eea5f41208028abd867d582493206c616333c639d8e4dc85b3cfdc; _gcl_au=1.1.289974844.1781257506; ua_id=Na2BktljeFGw79PDAAAAAFC0ZJFOhKGUdv4iHN0dNTg=; wxuin=81509940117479; rand_info=CAESIKac9XDxWnOTsviXCEh4yhgGa/IIrc3/vNFpciTuQYJT; slave_bizuin=3009828870; data_bizuin=3009828870; bizuin=3009828870; data_ticket=6MM7valOvnh4kpTLupIeZI7zuyE19sNjC6vyFwdLFKOisySPjfnCR9psu+rGN2zd; slave_sid=S2FsaV91MVZKNXVTbU53QlhoeW9CVkg5THE2VGFKZW8yN201bDJCdlFRcEVuSUVxQUpHUXkyZU5JMVlNWkFMT25jSUU0MDN0eTdIa2FtNHo4T296Y1NraG5fczAzUlRnWDJHYUFsTDhBUzRkaTlYU0RNYXFIWlVqRXEyeTdoUmowZTVOZVhJbFZPNmJ5Nlp4; slave_user=gh_63f0b28ab912; xid=94f78b635143039e4611ada1b61f3568; mm_lang=zh_CN; _clck=3009828870|1|g6z|0; _clsk=1daaqzk|1781704358359|1|1|mp.weixin.qq.com/weheat-agent/payload/record"
WECHAT_MP_TOKEN = "2101325"

# 公共请求头
HEADERS = {
    "Authorization": f"Bearer {API_TOKEN}",
    "Content-Type": "application/json",
}


def print_response(title: str, resp: requests.Response):
    """格式化打印响应"""
    print(f"\n{'='*60}")
    print(f"📌 {title}")
    print(f"🔗 {resp.request.method} {resp.url}")
    print(f"📊 Status: {resp.status_code}")
    try:
        data = resp.json()
        print(f"📦 Response:\n{json.dumps(data, ensure_ascii=False, indent=2)}")
    except:
        print(f"📦 Response: {resp.text[:500]}")
    print('='*60)
    return resp


# ============ 1. 健康检查 (无需认证) ============

def test_health():
    """测试服务健康状态"""
    print("\n" + "🚀"*30)
    print("开始微信公众号 API 测试")
    print("🚀"*30)
    
    # 1.1 存活检查
    resp = requests.get(f"{BASE_URL}/livez")
    print_response("存活检查 (livez)", resp)
    
    # 1.2 深度健康检查
    resp = requests.get(f"{BASE_URL}/api/health")
    print_response("深度健康检查", resp)
    
    # 1.3 API 统计
    resp = requests.get(f"{BASE_URL}/api/stats")
    print_response("API 统计信息", resp)


# ============ 2. 认证测试 ============

def test_auth():
    """测试认证机制"""
    print("\n" + "🔐"*30)
    print("认证测试")
    print("🔐"*30)
    
    # 2.1 无认证请求 (应失败)
    resp = requests.get(f"{BASE_URL}/api/v1/accounts")
    print_response("无认证请求 (预期 401)", resp)
    
    # 2.2 错误 Token (应失败)
    bad_headers = {"Authorization": "Bearer wrong-token"}
    resp = requests.get(f"{BASE_URL}/api/v1/accounts", headers=bad_headers)
    print_response("错误 Token (预期 401)", resp)
    
    # 2.3 正确认证
    resp = requests.get(f"{BASE_URL}/api/v1/accounts", headers=HEADERS)
    print_response("正确认证 (预期 200)", resp)


# ============ 3. 公众号登录 ============

def login_wechat_mp() -> Optional[str]:
    """
    导入 Cookie+Token 登录公众号
    返回 account_id
    """
    print("\n" + "🔑"*30)
    print("公众号登录")
    print("🔑"*30)
    
    if not WECHAT_MP_COOKIE or not WECHAT_MP_TOKEN:
        print("\n⚠️  请先在脚本顶部配置 WECHAT_MP_COOKIE 和 WECHAT_MP_TOKEN")
        print("   获取方法: 登录 mp.weixin.qq.com → F12 → Network → 复制 Cookie 和 URL 中的 token")
        return None
    
    # 3.1 通过 Cookie+Token 登录
    login_headers = {
        "Authorization": f"Bearer {API_TOKEN}",
        "X-WeChat-Token": WECHAT_MP_TOKEN,
        "X-WeChat-Cookie": WECHAT_MP_COOKIE,
    }
    resp = requests.post(f"{BASE_URL}/api/v1/internal/wechat-mp/login/cookie", headers=login_headers)
    result = print_response("Cookie+Token 登录", resp)
    
    data = result.json().get("data", {})
    account_id = data.get("account_id", "")
    
    if account_id:
        print(f"\n✅ 登录成功! account_id = {account_id}")
    else:
        print(f"\n❌ 登录失败: {data}")
        return None
    
    # 3.2 验证登录状态
    resp = requests.get(
        f"{BASE_URL}/api/v1/internal/wechat-mp/login/status",
        headers=HEADERS,
        params={"account_id": account_id}
    )
    print_response("登录状态检查", resp)
    
    return account_id


# ============ 4. 搜索公众号 ============

def test_search_account(account_id: str) -> Optional[str]:
    """搜索公众号, 返回第一个结果的 fakeid"""
    print("\n" + "🔍"*30)
    print("搜索公众号")
    print("🔍"*30)
    
    # 4.1 搜索公众号
    resp = requests.get(
        f"{BASE_URL}/api/v1/internal/wechat-mp/search-account",
        headers=HEADERS,
        params={
            "keyword": "人民日报",  # 搜索关键词, 可改为任意公众号
            "count": 5,
            "account_id": account_id,
        }
    )
    result = print_response("搜索公众号", resp)
    
    # 提取 fakeid
    data = result.json().get("data", {})
    items = data.get("list", []) if isinstance(data, dict) else []
    
    if items:
        fakeid = items[0].get("fakeid", "")
        nickname = items[0].get("nickname", "")
        print(f"\n✅ 找到公众号: {nickname} (fakeid: {fakeid})")
        return fakeid
    else:
        print("\n❌ 未找到公众号, 请检查关键词或 Cookie 是否有效")
        return None


# ============ 5. 获取文章列表 ============

def test_article_list(account_id: str, fakeid: str):
    """获取公众号文章列表"""
    print("\n" + "📄"*30)
    print("获取文章列表")
    print("📄"*30)
    
    resp = requests.get(
        f"{BASE_URL}/api/v1/internal/wechat-mp/article-list",
        headers=HEADERS,
        params={
            "account_id": account_id,
            "fakeid": fakeid,
            "offset": 0,
            "count": 10,
        }
    )
    result = print_response("文章列表", resp)
    
    data = result.json().get("data", {})
    articles = data.get("articles", [])
    print(f"\n📊 共 {data.get('total', 0)} 篇文章, 当前返回 {len(articles)} 篇")
    
    if articles:
        print("\n文章列表:")
        for i, article in enumerate(articles[:5], 1):
            title = article.get("title", "无标题")
            url = article.get("link", article.get("article_url", ""))
            print(f"  {i}. {title}")
            if url:
                print(f"     链接: {url[:80]}...")
    
    return articles


# ============ 6. 下载单篇文章 ============

def test_article_download(account_id: str, article_url: str):
    """下载单篇文章内容"""
    print("\n" + "📥"*30)
    print("下载单篇文章")
    print("📥"*30)
    
    resp = requests.get(
        f"{BASE_URL}/api/v1/internal/wechat-mp/article-download",
        headers=HEADERS,
        params={
            "account_id": account_id,
            "url": article_url,
        }
    )
    result = print_response("文章下载", resp)
    
    data = result.json().get("data", {})
    print(f"\n📝 标题: {data.get('title', '')}")
    print(f"📝 作者: {data.get('author', '')}")
    content = data.get('content_text', '')
    print(f"📝 正文长度: {len(content)} 字符")
    if content:
        print(f"📝 正文预览: {content[:200]}...")
    
    return data


# ============ 7. 批量采集文章 ============

def test_article_collect(account_id: str, account_name: str = "测试公众号"):
    """批量采集公众号文章"""
    print("\n" + "📦"*30)
    print("批量采集文章")
    print("📦"*30)
    
    resp = requests.post(
        f"{BASE_URL}/api/v1/internal/wechat-mp/article-collect",
        headers=HEADERS,
        params={
            "account_name": account_name,
            "account_id": account_id,
            "limit": 5,
        }
    )
    result = print_response("批量采集", resp)
    
    data = result.json().get("data", {})
    print(f"\n📊 采集任务: {data.get('task_id', '')}")
    print(f"📊 状态: {data.get('status', '')}")
    print(f"📊 采集数量: {data.get('collected', 0)}/{data.get('total', 0)}")
    
    return data


# ============ 8. 查看已采集文章 ============

def test_collected_articles():
    """查看已采集的文章列表"""
    print("\n" + "📋"*30)
    print("已采集文章列表")
    print("📋"*30)
    
    resp = requests.get(
        f"{BASE_URL}/api/v1/internal/wechat-mp/articles",
        headers=HEADERS,
        params={"page": 1, "page_size": 10}
    )
    result = print_response("已采集文章", resp)
    return result.json().get("data", {})


# ============ 9. 粉丝统计 (受限接口) ============

def test_follower_stats(account_id: str):
    """测试粉丝统计 (受限接口)"""
    print("\n" + "👥"*30)
    print("粉丝统计 (受限接口)")
    print("👥"*30)
    
    resp = requests.get(
        f"{BASE_URL}/api/v1/internal/wechat-mp/follower-stats",
        headers=HEADERS,
        params={"account_id": account_id}
    )
    result = print_response("粉丝统计", resp)
    return result.json().get("data", {})


# ============ 10. 账号管理 ============

def test_account_management():
    """测试账号管理功能"""
    print("\n" + "👤"*30)
    print("账号管理")
    print("👤"*30)
    
    # 10.1 列出所有账号
    resp = requests.get(f"{BASE_URL}/api/v1/accounts", headers=HEADERS)
    result = print_response("账号列表", resp)
    
    # 10.2 按平台筛选
    resp = requests.get(
        f"{BASE_URL}/api/v1/accounts",
        headers=HEADERS,
        params={"platform": "wechat_mp"}
    )
    print_response("公众号账号列表", resp)
    
    # 10.3 账号健康检查
    resp = requests.get(f"{BASE_URL}/api/v1/accounts/health", headers=HEADERS)
    print_response("账号健康检查", resp)
    
    return result.json().get("data", {})


# ============ 主流程 ============

def main():
    """完整测试流程"""
    
    # Step 1: 健康检查
    test_health()
    
    # Step 2: 认证测试
    test_auth()
    
    # Step 3: 账号管理
    test_account_management()
    
    # Step 4: 公众号登录 (需要配置 Cookie/Token)
    account_id = login_wechat_mp()
    
    if not account_id:
        print("\n" + "⚠️"*30)
        print("未配置 Cookie/Token, 跳过后续公众号专属测试")
        print("请在脚本顶部配置 WECHAT_MP_COOKIE 和 WECHAT_MP_TOKEN 后重新运行")
        print("⚠️"*30)
        return
    
    # Step 5: 搜索公众号
    fakeid = test_search_account(account_id)
    
    if not fakeid:
        print("\n⚠️ 未搜索到公众号, 跳过文章相关测试")
        return
    
    # Step 6: 获取文章列表
    articles = test_article_list(account_id, fakeid)
    
    # Step 7: 下载单篇文章 (如果有)
    if articles:
        article_url = articles[0].get("link", articles[0].get("article_url", ""))
        if article_url:
            test_article_download(account_id, article_url)
    
    # Step 8: 批量采集
    test_article_collect(account_id, "测试公众号")
    
    # Step 9: 查看已采集文章
    test_collected_articles()
    
    # Step 10: 粉丝统计 (受限)
    test_follower_stats(account_id)
    
    print("\n" + "✅"*30)
    print("所有测试完成!")
    print("✅"*30)


if __name__ == "__main__":
    main()
