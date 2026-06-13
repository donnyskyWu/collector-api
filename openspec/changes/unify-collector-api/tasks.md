# Tasks: unify-collector-api

> 高层任务清单（open 阶段初稿）。详细子任务在 design / build 阶段细化。

## 1. 项目骨架与配置
- [ ] 1.1 建立目录结构：`app/`、`app/core/`、`app/models/`、`platforms/`、`libs/`、`data/`、`tests/`
- [ ] 1.2 `app/config.py`：pydantic-settings 全局配置（HOST/PORT/认证/限流/数据目录）
- [ ] 1.3 `requirements.txt` / `pyproject.toml` / `.env.example` / `.gitignore`
- [ ] 1.4 `app/main.py`：FastAPI 入口 + lifespan + CORS + 中间件挂载

## 2. 共享基础设施层 (shared-infrastructure)
- [ ] 2.1 `app/core/guardian.py`：SlidingWindow + CircuitBreaker + RateLimiter（合并三处实现）
- [ ] 2.2 `app/core/store.py`：JsonStore（文件锁+原子写）+ SqliteStore
- [ ] 2.3 `app/core/security.py`：APIAuthMiddleware（Bearer Token + X-App-Id）
- [ ] 2.4 `app/core/middleware.py`：请求日志 + API 统计 + request_id 注入
- [ ] 2.5 `app/core/response.py`：统一响应包装 `{code,message,data,request_id,timestamp}`
- [ ] 2.6 `app/core/exceptions.py`：全局异常处理 + 错误码映射（40001~40008）
- [ ] 2.7 `app/models/common.py`：ApiResponse / 分页模型（游标 + Offset）
- [ ] 2.8 共享层单元测试

## 3. 统一路由契约 (unified-routing)
- [ ] 3.1 `app/router.py`：顶层路由聚合，挂载各平台 router
- [ ] 3.2 URL 结构标准化为 `/api/v1/{internal|external}/{platform}/*`
- [ ] 3.3 留桩端点机制（未实现模块返回 not_implemented / 40007）
- [ ] 3.4 OpenAPI 文档完整性（25 个文档接口 + 现有增强接口全部可见）
- [ ] 3.5 （可选）旧 URL → 新 URL 过渡兼容映射

## 4. 平台迁入：抖音 (platform-douyin)
- [ ] 4.1 迁移 `platforms/douyin`（client/endpoints/abogus/models）
- [ ] 4.2 改用共享 guardian / store
- [ ] 4.3 端点对齐：video-list / video-stats / follower-list（internal）
- [ ] 4.4 外部端点：parse-video / video-download（external）
- [ ] 4.5 follower-stats 当日新增/掉粉 → 占位
- [ ] 4.6 保留增强：profile / videos-stats 汇总 / following

## 5. 平台迁入：B站 (platform-bilibili)
- [ ] 5.1 迁移 `platforms/bilibili`（client/models/session）
- [ ] 5.2 改用共享 store；URL 迁到 `internal/bilibili`
- [ ] 5.3 保留全部能力：登录/用户/视频列表+详情/搜索/下载/字幕

## 6. 平台迁入：快手 (platform-kuaishou)
- [ ] 6.1 迁移 `快手采集`（kuaishou_api / kuaishou_internal）
- [ ] 6.2 external：parse-video / video-download / search-video / user-videos
- [ ] 6.3 internal：follower-stats / follower-list / video-list / video-stats
- [ ] 6.4 套统一响应/认证（已基本对齐，做适配）

## 7. 平台迁入：微信视频号 (platform-wechat-channels)
- [ ] 7.1 迁移 `wechat-video-api` + `wx_video_sdk` → `libs/`
- [ ] 7.2 改用共享 guardian / store / 认证
- [ ] 7.3 端点对齐：follower-stats / video-list / video-stats（internal）
- [ ] 7.4 follower-list 独立端点（新建）
- [ ] 7.5 保留增强：直播日汇总 / 粉丝趋势 / 账号统计 / 评论

## 8. 平台迁入：抖音直播 (platform-douyin-live)
- [ ] 8.1 迁移 `douyin-live-api`（playwright service）
- [ ] 8.2 端点对齐：live-list / live-stats（internal）
- [ ] 8.3 保留超全字段（音浪/在线峰值/转化率）

## 9. 平台迁入：微信公众号 (platform-wechat-mp)
- [ ] 9.1 迁移 `core/` + `scraper/` + 公众号逻辑
- [ ] 9.2 SQLite 文章存储接入共享 SqliteStore
- [ ] 9.3 端点对齐：article-list（internal）
- [ ] 9.4 follower-stats / follower-list / article-stats（阅读量）→ 占位
- [ ] 9.5 保留增强：搜索 / 文章正文采集 / 批量采集

## 10. 留桩模块（本次仅占位）
- [ ] 10.1 服务号（wechat-service）端点留桩
- [ ] 10.2 企业微信（wecom）customer-list 留桩
- [ ] 10.3 外部视频号（external/wechat-channels）follower-stats / search-video 留桩

## 11. 验证与文档
- [ ] 11.1 各平台 smoke test
- [ ] 11.2 OpenAPI 与规范文档接口索引（25 项）核对
- [ ] 11.3 README + 部署说明（含 Playwright 依赖）
