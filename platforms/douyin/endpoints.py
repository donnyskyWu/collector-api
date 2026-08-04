"""抖音 Web API 端点定义"""

DOUYIN_DOMAIN = "https://www.douyin.com"

# ─── 基础参数 ───────────────────────────────────────────────
BASE_PARAMS = {
    "device_platform": "webapp",
    "aid": "6383",
    "channel": "channel_pc_web",
}

# ─── 需要 a_bogus 签名的端点 ──────────────────────────────
ENDPOINTS_NEEDING_SIGN = {
    f"{DOUYIN_DOMAIN}/aweme/v1/web/aweme/detail/",        # 作品详情
    f"{DOUYIN_DOMAIN}/aweme/v1/web/music/aweme/",         # 音乐作品
    f"{DOUYIN_DOMAIN}/aweme/v1/web/user/follower/list/",  # 粉丝列表
}

# ─── API 端点 ────────────────────────────────────────────────
USER_PROFILE = f"{DOUYIN_DOMAIN}/aweme/v1/web/user/profile/other/"
USER_PROFILE_SELF = f"{DOUYIN_DOMAIN}/aweme/v1/web/user/profile/self/"
USER_POST = f"{DOUYIN_DOMAIN}/aweme/v1/web/aweme/post/"
USER_FAVORITE = f"{DOUYIN_DOMAIN}/aweme/v1/web/aweme/favorite/"
USER_FOLLOWING = f"{DOUYIN_DOMAIN}/aweme/v1/web/user/following/list/"
USER_FOLLOWER = f"{DOUYIN_DOMAIN}/aweme/v1/web/user/follower/list/"
POST_DETAIL = f"{DOUYIN_DOMAIN}/aweme/v1/web/aweme/detail/"
USER_COLLECTION = f"{DOUYIN_DOMAIN}/aweme/v1/web/aweme/listcollection/"
GENERAL_SEARCH = f"{DOUYIN_DOMAIN}/aweme/v1/web/general/search/single/"
SEARCH_STREAM = f"{DOUYIN_DOMAIN}/aweme/v1/web/general/search/stream/"
LIVE_FEED = f"{DOUYIN_DOMAIN}/webcast/web/feed/follow/"
USER_SEARCH = f"{DOUYIN_DOMAIN}/aweme/v1/web/discover/search/"

# ─── 响应状态码 ───────────────────────────────────────────────
# 正常：status_code=0
# 需要登录：status_code=100003 或 5
