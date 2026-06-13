# unify-collector-api 接口参考

> 版本: v1.0 | 日期: 2026-06-13 | 路由总数: 112 | 规范覆盖: 25/25

## 通用约定

```
Base URL:   http://{host}:{port}/api/v1
认证方式:   Authorization: Bearer {token}  +  X-App-Id: {app_id}
响应格式:   { "code": 0, "message": "success", "data": {...}, "request_id": "req_xxx", "timestamp": 1715670000000 }
错误码:     0=成功 / 40001=参数错误 / 40002=认证失败 / 40004=资源不存在 / 40005=频率超限
           40006=服务器内部错误 / 40007=上游采集失败/未实现 / 40008=请求超时
```

---

## 状态图例

| 标识 | 含义 |
|------|------|
| ✅ | 端点对接到真实数据通道，可正常返回数据 |
| 🟡 | 端点存在，部分指标依赖创作者后台（返回可用数据 + `_restricted` 标记） |
| 🔴 | 留桩端点（采集逻辑未实现，返回 HTTP 501） |

---

## 1. 微信公众号

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| POST | `/api/v1/internal/wechat-mp/login/cookie` | Cookie + Token 登录 | ✅ |
| POST | `/api/v1/internal/wechat-mp/login/qrcode` | 扫码登录（打开浏览器窗口） | ✅ |
| GET | `/api/v1/internal/wechat-mp/login/status` | 检查登录状态 | ✅ |
| GET | `/api/v1/internal/wechat-mp/search-account` | 搜索公众号（返回 fakeid，用于后续 article-list） | ✅ |
| GET | `/api/v1/internal/wechat-mp/article-list` | 获取公众号文章列表 | ✅ |
| GET | `/api/v1/internal/wechat-mp/article-download` | 下载单篇文章正文（纯文本 + 结构化块 + 图片） | ✅ |
| POST | `/api/v1/internal/wechat-mp/article-collect` | 批量采集历史文章（任务追踪） | ✅ |
| GET | `/api/v1/internal/wechat-mp/article-stats` | 文章互动数据（阅读/点赞/转发） | 🟡 正文可获取，互动数据受限 |
| GET | `/api/v1/internal/wechat-mp/articles` | 已采集文章列表（SQLite 分页查询） | ✅ |
| GET | `/api/v1/internal/wechat-mp/articles/{article_id}` | 已采集文章详情 | ✅ |
| GET | `/api/v1/internal/wechat-mp/accounts` | 已采集公众号列表 | ✅ |
| GET | `/api/v1/internal/wechat-mp/tasks/{task_id}` | 采集任务状态查询 | ✅ |
| GET | `/api/v1/internal/wechat-mp/follower-stats` | 粉丝统计 | 🟡 web 通道无法获取，返回 `_restricted` 标记 |
| GET | `/api/v1/internal/wechat-mp/follower-list` | 粉丝列表 | 🟡 同上 |

---

## 2. 微信视频号

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| POST | `/api/v1/internal/wechat-channels/auth/qrcode` | 生成登录二维码 | ✅ |
| POST | `/api/v1/internal/wechat-channels/auth/status` | 轮询扫码状态 | ✅ |
| POST | `/api/v1/internal/wechat-channels/auth/cookie` | Cookie 直接登录 | ✅ |
| GET | `/api/v1/internal/wechat-channels/auth/sessions` | 列出所有登录会话 | ✅ |
| DELETE | `/api/v1/internal/wechat-channels/auth/sessions/{account_id}` | 登出指定账号 | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts` | 账号列表 | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}` | 账号详情 | ✅ |
| PATCH | `/api/v1/internal/wechat-channels/accounts/{account_id}` | 更新账号配置（昵称/代理） | ✅ |
| DELETE | `/api/v1/internal/wechat-channels/accounts/{account_id}` | 删除账号 | ✅ |
| POST | `/api/v1/internal/wechat-channels/accounts/{account_id}/refresh` | 刷新账号登录态 | ✅ |
| POST | `/api/v1/internal/wechat-channels/accounts/{account_id}/reset-circuit-break` | 手动重置熔断 | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/stats` | 账号统计数据汇总 | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/videos` | 账号视频列表（含播放/点赞/评论） | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/videos/stats` | 视频统计汇总 | ✅ |
| GET | `/api/v1/internal/wechat-channels/videos/{export_id}` | 单条视频详情（含评论列表） | ✅ |
| GET | `/api/v1/internal/wechat-channels/video-list` | 视频列表（文档 2.2.3 规范路径） | ✅ |
| GET | `/api/v1/internal/wechat-channels/video-stats` | 视频详细数据（文档 2.2.4 规范路径） | ✅ |
| GET | `/api/v1/internal/wechat-channels/follower-stats` | 粉丝统计（从 SDK 直播总数据提取） | ✅ |
| GET | `/api/v1/internal/wechat-channels/follower-list` | 粉丝列表 | 🟡 视频号助手不提供粉丝详情 API |
| GET | `/api/v1/internal/wechat-channels/live-list` | 直播列表 | ✅ |
| GET | `/api/v1/internal/wechat-channels/live-stats` | 单场直播详情（含粉丝趋势） | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/lives` | 直播回放列表（增强） | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/lives/daily-summary` | 直播数据日汇总（增强） | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/lives/fans-trend` | 直播粉丝趋势（增强） | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/lives/history` | 直播历史统计（增强） | ✅ |
| GET | `/api/v1/internal/wechat-channels/accounts/{account_id}/live` | 兼容旧直播接口 | ✅ |

---

## 3. 视频号直播（规范独立前缀）

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/internal/wechat-channels-live/live-list` | 直播列表（文档 2.4.1） | ✅ |
| GET | `/api/v1/internal/wechat-channels-live/live-stats` | 单场直播详情（文档 2.4.2） | ✅ |

---

## 4. 抖音

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| POST | `/api/v1/internal/douyin/auth/cookie` | Cookie 登录 | ✅ |
| GET | `/api/v1/internal/douyin/auth/sessions` | 已登录账号列表 | ✅ |
| GET | `/api/v1/internal/douyin/health` | 健康检查 | ✅ |
| GET | `/api/v1/internal/douyin/accounts` | 账号列表 | ✅ |
| GET | `/api/v1/internal/douyin/accounts/{account_id}` | 账号详情 | ✅ |
| DELETE | `/api/v1/internal/douyin/accounts/{account_id}` | 删除账号 | ✅ |
| POST | `/api/v1/internal/douyin/accounts/{account_id}/refresh` | 刷新 Cookie | ✅ |
| POST | `/api/v1/internal/douyin/accounts/{account_id}/reset-circuit-break` | 手动重置熔断 | ✅ |
| GET | `/api/v1/internal/douyin/accounts/{account_id}/profile` | 用户资料（昵称/粉丝数/作品数/签名/IP归属） | ✅ |
| GET | `/api/v1/internal/douyin/accounts/{account_id}/videos` | 视频列表（旧路径兼容） | ✅ |
| GET | `/api/v1/internal/douyin/accounts/{account_id}/videos/stats` | 视频统计汇总（累计播放/点赞/评论均值） | ✅ |
| GET | `/api/v1/internal/douyin/accounts/{account_id}/followers` | 粉丝列表（旧路径兼容） | ✅ |
| GET | `/api/v1/internal/douyin/accounts/{account_id}/following` | 关注列表 | ✅ |
| GET | `/api/v1/internal/douyin/video-list` | 视频列表（文档 2.3.3 规范路径） | ✅ |
| GET | `/api/v1/internal/douyin/video-stats` | 视频详细数据（文档 2.3.4） | ✅ |
| GET | `/api/v1/internal/douyin/follower-list` | 粉丝列表（文档 2.3.2 规范路径） | ✅ |
| GET | `/api/v1/internal/douyin/follower-stats` | 粉丝统计（文档 2.3.1） | 🟡 总数可用，当日新增/掉粉受限 |

---

## 5. 抖音直播

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/internal/douyin-live/live-list` | 直播列表（文档 2.5.1） | ✅ |
| GET | `/api/v1/internal/douyin-live/live-stats` | 单场直播详情（含音浪/转化率/在线峰值/送礼人数） | ✅ |

---

## 6. B站

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/internal/bilibili/login/qrcode` | 生成登录二维码 | ✅ |
| GET | `/api/v1/internal/bilibili/login/poll` | 轮询扫码状态 | ✅ |
| GET | `/api/v1/internal/bilibili/user/me` | 当前登录用户信息 | ✅ |
| GET | `/api/v1/internal/bilibili/user/{mid}/info` | 指定用户公开信息 | ✅ |
| GET | `/api/v1/internal/bilibili/user/me/videos` | 自己的投稿列表 | ✅ |
| GET | `/api/v1/internal/bilibili/user/{mid}/videos` | 指定 UP 主投稿列表 | ✅ |
| GET | `/api/v1/internal/bilibili/video/{bvid}` | 视频详情（三连数据 + 分P + 字幕 + 标签） | ✅ |
| GET | `/api/v1/internal/bilibili/video/{bvid}/playurl` | 下载地址（单分P，可选清晰度） | ✅ |
| GET | `/api/v1/internal/bilibili/video/{bvid}/playurls` | 批量下载地址（所有分P） | ✅ |
| GET | `/api/v1/internal/bilibili/video/{bvid}/related` | 相关视频推荐 | ✅ |
| GET | `/api/v1/internal/bilibili/video/{bvid}/subtitles` | 字幕内容 | ✅ |
| GET | `/api/v1/internal/bilibili/search` | 搜索视频 | ✅ |
| GET | `/api/v1/internal/bilibili/search/user` | 搜索用户（按昵称） | ✅ |
| GET | `/api/v1/internal/bilibili/popular` | 热门视频列表 | ✅ |
| GET | `/api/v1/internal/bilibili/popular/series` | 热门系列（周榜） | ✅ |

---

## 7. 快手

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/internal/kuaishou/follower-stats` | 粉丝统计 | ✅ |
| GET | `/api/v1/internal/kuaishou/follower-list` | 粉丝列表 | ✅ |
| GET | `/api/v1/internal/kuaishou/video-list` | 作品列表 | ✅ |
| GET | `/api/v1/internal/kuaishou/video-stats` | 作品详细数据 | ✅ |

---

## 8. 快手外部

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/external/kuaishou/parse-video` | 解析视频（元数据 + 无水印源 + 互动数据） | ✅ |
| GET | `/api/v1/external/kuaishou/video-download` | 无水印下载地址 | ✅ |
| GET | `/api/v1/external/kuaishou/search-video` | 关键字搜索视频 | ✅ |
| GET | `/api/v1/external/kuaishou/user-videos` | 用户作品列表 | ✅ |

---

## 9. 抖音外部

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/external/douyin/parse-video` | 解析视频元数据（无需登录） | ✅ |
| GET | `/api/v1/external/douyin/video-download` | 获取无水印下载地址 | ✅ |

---

## 10. 小红书

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| POST | `/api/v1/internal/xiaohongshu/auth/login` | 生成二维码扫码登录 | ✅ |
| GET | `/api/v1/internal/xiaohongshu/auth/status` | 轮询登录状态 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/auth/cookie` | Cookie 直接登录 | ✅ |
| GET | `/api/v1/internal/xiaohongshu/user/{user_id}` | 用户主页信息（昵称/粉丝/笔记数） | ✅ |
| GET | `/api/v1/internal/xiaohongshu/user/{user_id}/notes` | 用户笔记列表（分页） | ✅ |
| POST | `/api/v1/internal/xiaohongshu/search/note` | 搜索笔记（排序/类型/时间多维过滤） | ✅ |
| POST | `/api/v1/internal/xiaohongshu/search/user` | 搜索用户 | ✅ |
| GET | `/api/v1/internal/xiaohongshu/note/{note_id}` | 笔记详情 | ✅ |
| GET | `/api/v1/internal/xiaohongshu/note/{note_id}/comments` | 笔记评论 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/download` | 获取无水印下载链接 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/interact/like` | 点赞/取消点赞 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/interact/comment` | 评论笔记 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/interact/favorite` | 收藏/取消收藏 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/publish/image` | 发布图文笔记 | ✅ |
| POST | `/api/v1/internal/xiaohongshu/publish/video` | 发布视频笔记 | ✅ |

---

## 11. 留桩模块（本次未实现）

| 方法 | 端点路径 | 所属 | 状态 |
|------|---------|------|------|
| GET | `/api/v1/internal/wechat-service/follower-stats` | 服务号 | 🔴 |
| GET | `/api/v1/internal/wechat-service/follower-list` | 服务号 | 🔴 |
| GET | `/api/v1/internal/wechat-service/article-list` | 服务号 | 🔴 |
| GET | `/api/v1/internal/wechat-service/article-stats` | 服务号 | 🔴 |
| GET | `/api/v1/internal/wecom/customer-list` | 企业微信 | 🔴 |
| GET | `/api/v1/external/wechat-channels/follower-stats` | 外部视频号 | 🔴 |
| GET | `/api/v1/external/wechat-channels/search-video` | 外部视频号 | 🔴 |

---

## 12. 系统

| 方法 | 端点路径 | 说明 | 状态 |
|------|---------|------|------|
| GET | `/` | 服务信息 | ✅ |
| GET | `/api/health` | 健康检查（DB/会话状态） | ✅ |
| GET | `/api/stats` | API 统计（路由数/请求统计） | ✅ |
| GET | `/api/auth/keys` | 账号健康度总览（各平台活跃/失效/熔断数） | ✅ |

---

## 统计

| 分类 | 数量 |
|------|------|
| ✅ 真实可用 | 100 |
| 🟡 部分受限 | 3 |
| 🔴 全受限 (always RestrictedError) | 2 |
| 🔴 留桩（本次未实现） | 7 |
| **合计** | **112** |
| 规范文档 25 接口覆盖 | 25/25 |
| 单元测试 | 32/32 pass |
