## Why

当前「采集 api 测试」目录里散落着 **6 个独立的采集服务**（微信公众号、微信视频号、抖音、抖音直播、B站、快手），它们各自是独立的 FastAPI 应用、各自实现了一遍认证 / 限流 / 存储 / 日志，存在大量重复代码、3 种互不兼容的架构模式、以及无法共存的 URL 前缀冲突（视频号与抖音直播都占用 `/api/v1/*`）。

与此同时，公司《自媒体运营数据分析平台 — API 接口规范文档 v1.0》对这些采集能力提出了**统一的对外契约**：统一 Base URL（`/api/v1`）、统一 `internal/external` 分类、统一 Bearer Token + X-App-Id 认证、统一 `{code, message, data, request_id, timestamp}` 响应格式。现有服务**没有一个**符合这套规范。

本次变更将这 6 个服务**整合为单一 FastAPI 服务**，套上文档规范的统一外壳，同时把现有所有已实现能力（含文档未要求的 B站 / 快手 / 文章正文采集等）完整保留封装。

## What Changes

- **整合为单进程**：6 个独立 FastAPI 应用合并为一个 `app/main.py` 入口，各平台以模块形式挂载。
- **提取共享基础设施层**：将分散在各服务里的断路器、滑动窗口限流、JSON/SQLite 存储、Bearer Token 认证、请求日志中间件、统一响应包装，提取为 `app/core/` 共享层（共享类、不共享实例，各平台传参实例化）。
- **平台模块化**：每个平台收敛到 `platforms/<name>/` 目录，遵循统一合约（必须暴露 `router`，至少含 `router.py` / `models.py` / `client.py`）。沿用现有 `platforms/douyin`、`platforms/bilibili` 已验证的模块模式。
- **URL 标准化** **BREAKING**：全部端点迁移到文档规定的 `/api/v1/{internal|external}/{platform}/*` 形态。破坏性变更明细：
  - 微信公众号 `/api/*` → `/api/v1/internal/wechat-mp/*`
  - 抖音 `/api/douyin/*` → `/api/v1/internal/douyin/*`（及 `/api/v1/external/douyin/*`）
  - B站 `/api/bilibili/*` → `/api/v1/internal/bilibili/*`（文档无要求，作为内部平台保留）
  - 微信视频号 `/api/v1/*` → `/api/v1/internal/wechat-channels/*`
  - 抖音直播 `/api/v1/douyin/*` → `/api/v1/internal/douyin-live/*`
  - 快手 `/api/v1/external/kuaishou/*` 与 `/api/v1/internal/kuaishou/*`（已对齐，保留）
- **统一响应格式**：所有端点返回 `{code, message, data, request_id, timestamp}`，错误码遵循文档第 4 节（40001~40008）。
- **统一认证（两层解耦）**：对外（调用方）用文档规定的 `Authorization: Bearer {token}` + `X-App-Id`；对内（采集层调用各平台）继续用 Cookie / 平台凭据。两层互不耦合。
- **占位 + 渐进**：文档要求但平台公开接口拿不到的「创作者后台数据」（如抖音/公众号的当日新增粉丝、掉粉数、文章阅读量），端点先返回明确错误码（`40007 服务不可用` / `not_implemented`），不阻塞整体交付，后续以增量 change 补齐数据通道。
- **未实现模块留桩**：本次不做的服务号、企业微信、外部视频号搜索，端点保留并出现在 OpenAPI 文档中，调用时返回 `not_implemented`，保证对外契约完整。

### 非目标（Non-Goals）

- **不实现**服务号、企业微信、外部视频号搜索的采集逻辑（仅留桩）。
- **不接入**各平台官方开放平台 API（AppID+AppSecret 换取后台数据），本次仍以现有 Cookie/web 通道为准。
- **不迁移**参考项目 `douyin-main/`、第三方库源码 `tls-requests/`、`cf-clearance-scraper/`、各类一次性脚本（`capture_*.py` 等）。
- **不改动**原「采集 api 测试」目录（保留作参考），新代码在 `unify-collector-api/` 独立目录从零搭建并迁移。

## Capabilities

### New Capabilities

- `shared-infrastructure`: 公共基础设施层 —— 断路器、滑动窗口/冷却限流器、JSON & SQLite 双后端存储、Bearer Token + X-App-Id 认证、请求日志中间件、统一响应包装与错误码、`request_id` 注入。
- `account-management`: 账号生命周期与保活引擎（**系统核心能力**）—— 数百账号 × 多平台矩阵运营场景下的统一账号注册表（SQLite，经 Repository 隔离）、统一账号状态机（active / cookie_expired / circuit_broken / relogin_needed）、单机 async 巡检保活引擎、平台特定 KeepAliveStrategy（自动续期/探活）、混合保活（自动续 + 续不动进待人工队列 + 告警）、账号健康度聚合视图（供聚合平台批量查询）。
- `unified-routing`: 统一路由与 API 规范契约 —— `/api/v1/{internal|external}/{platform}/*` 路由结构、统一响应/错误格式、分页规范（游标 + Offset）、平台模块挂载约定、留桩端点行为、Bearer+X-App-Id 认证与 account_id 账号定位（app_id/open_id 预留）。
- `platform-wechat-mp`: 微信公众号平台模块 —— 文章列表（对齐文档）+ 现有增强能力（搜索、文章详情/正文采集、批量采集）；粉丝统计/列表/文章阅读量等后台数据留占位。
- `platform-wechat-channels`: 微信视频号平台模块 —— 粉丝统计、视频列表、视频详情（对齐文档）+ 现有增强（直播日汇总、粉丝趋势、账号统计、评论）。
- `platform-douyin`: 抖音平台模块 —— 视频列表、视频详情、粉丝列表（对齐文档）+ 现有增强（用户资料、视频统计汇总、关注列表）+ 外部解析视频/下载地址；当日新增/掉粉留占位。
- `platform-douyin-live`: 抖音直播平台模块 —— 直播列表、单场直播详情（对齐文档，现有字段超全：音浪/在线峰值/转化率）。
- `platform-bilibili`: B站平台模块 —— 登录、用户信息、视频列表/详情、搜索、下载地址、字幕（文档未要求，作为内部平台完整保留）。
- `platform-kuaishou`: 快手平台模块 —— 外部解析/下载/搜索/用户作品 + 内部粉丝统计/列表/作品列表/详情（已对齐文档规范，迁入整合）。

### Modified Capabilities

（无 —— 当前项目尚无 `openspec/specs/` 下的已发布 capability，全部为新建。）

## Impact

- **新增代码目录**：`/Users/chiron/项目测试/unify-collector-api/`（独立 git 仓库），包含 `app/`、`platforms/`、`libs/`、`data/`、`tests/`。
- **迁移来源**：原 `采集 api 测试/` 下的 `main.py`、`core/`、`scraper/`、`api/`、`platforms/douyin`、`platforms/bilibili`、`wechat-video-api/`、`douyin-live-api/`、`快手采集/`、`wx_video_sdk/`（→ `libs/`）。
- **受影响调用方**：所有现有 API 调用方 —— URL 全部变更（**BREAKING**）。调用方为公司内部其他项目；过渡期可在入口提供旧路径兼容/重定向（design 阶段决定）。
- **依赖**：FastAPI、uvicorn、pydantic、pydantic-settings、requests、curl_cffi、playwright（视频号/抖音直播/快手内部采集）、wx_video_sdk（视频号 SDK）。
- **外部服务**：调用微信公众平台、channels.weixin.qq.com、www.douyin.com、anchor.douyin.com、快手、B站等各平台 web 接口（不变）。
