# Comet Design Handoff

- Change: unify-collector-api
- Phase: design
- Mode: compact
- Context hash: 055813dde54d55824111d22dd6ec8e2f9e2d12a63bfed81292c927179d113d7f

Generated-by: comet-handoff.sh

OpenSpec remains the canonical capability spec. This handoff is a deterministic, source-traceable context pack, not an agent-authored summary.

## openspec/changes/unify-collector-api/proposal.md

- Source: openspec/changes/unify-collector-api/proposal.md
- Lines: 1-57
- SHA256: 8ee517fc68f2704370739077ddba883f4868aee4527381e337e93e525d6a837c

```md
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
```

## openspec/changes/unify-collector-api/design.md

- Source: openspec/changes/unify-collector-api/design.md
- Lines: 1-84
- SHA256: d0b51f38b6ed1e1ae05c70b16c39618d2f6800c3eabd312d9c8598d3cef3f357

[TRUNCATED]

```md
## Context

原「采集 api 测试」目录下有 6 个独立 FastAPI 服务，存在 3 种架构模式：
- **模式 A（模块化）**：`platforms/douyin`、`platforms/bilibili` —— 每个平台是独立 Python 包，暴露 `router`。
- **模式 B（独立应用）**：`wechat-video-api`、`douyin-live-api`、`快手采集` —— 各自完整的 FastAPI app + config/store/guardian/middleware。
- **模式 C（单体）**：微信公众号逻辑直接写在 `main.py` + `core/` + `scraper/`。

`wechat-video-api` 的基础设施最成熟（pydantic-settings 配置、文件锁 JSON 存储、断路器、中间件、token 认证）；`platforms/douyin` 的 guardian（滑动窗口 + 断路器）最完整；`快手采集` 的对外契约（Bearer Token + 统一错误格式）最贴合规范文档。

约束：
- 必须符合《自媒体运营平台 API 规范文档 v1.0》对外契约（URL/认证/响应格式/错误码/分页）。
- 调用方为公司内部其他项目，可承受一次性 URL 破坏性变更。
- 部分文档要求的「创作者后台数据」现有 web/Cookie 通道拿不到。

## Goals / Non-Goals

**Goals:**
- 6 个服务整合为单一 FastAPI 进程，单一入口、单一端口。
- 提取薄共享层（`app/core/`），消除认证/限流/存储/日志的重复实现。
- 全部端点对齐文档规范：`/api/v1/{internal|external}/{platform}/*`、统一响应格式、统一错误码、统一分页。
- 现有所有已实现能力完整保留（含文档未要求的 B站/快手/正文采集等）。
- 对外 Token 认证与对内 Cookie 采集两层解耦。

**Non-Goals:**
- 不实现服务号/企微/外部视频号搜索的采集逻辑（仅留桩）。
- 不接入官方开放平台 API（AppID+AppSecret）。
- 不改动原参考目录；不迁移第三方库源码与一次性脚本。

## Decisions

### D1：单进程 + 平台模块挂载（而非微服务 / API 网关）
单 FastAPI app，各平台 `router` 通过 `include_router` 挂载。
- **Why**：调用量与团队规模不需要微服务的运维成本；模块化已能隔离平台。`platforms/` 模式已验证可行。
- **Alternative**：保留多服务 + 加 Nginx/网关聚合 → 增加部署复杂度、仍有重复基础设施，否决。

### D2：薄共享类、厚平台（共享代码不共享状态）
`app/core/guardian.py` 提供 `SlidingWindow` / `CircuitBreaker` / `RateLimiter` 类；各平台传入自己的阈值实例化（微信公号 6/min、抖音 10/min、B站 15/min 等，参照文档 6.3 速率建议）。
- **Why**：阈值平台相关（微信风控严，抖音宽松），共享实例会互相干扰。
- **Alternative**：全局单例限流器 → 平台间互相拖累，否决。

### D3：双存储后端，平台自选
`app/core/store.py` 提供 `JsonStore`（文件锁+原子写，取自 wechat-video-api）与 `SqliteStore`（取自 main.py 文章存储）。公众号文章用 SQLite，其余平台凭据/配置用 JSON。
- **Why**：文章数据量大需查询；凭据用 JSON 更简单。强行统一牺牲各自优势。

### D4：统一响应包装中间件 + 错误码映射
统一返回 `{code, message, data, request_id, timestamp}`；异常 → 文档错误码（40001~40008）。`request_id` 由中间件注入。
- **Why**：对外契约一致性是文档硬要求。
- **Alternative**：每个端点手写包装 → 易遗漏、不一致，否决。

### D5：认证两层解耦
对外 `APIAuthMiddleware` 校验 `Authorization: Bearer` + `X-App-Id`；对内各平台 `client` 用 Cookie/平台凭据调用上游。两层无耦合。
- **Why**：文档对外要 Token，但采集层技术上靠 Cookie，二者无法合一。

### D6：占位 + 留桩策略
- 拿不到的后台数据端点：返回 `40007` + 明确 message，OpenAPI 标注「依赖后台数据通道，待补」。
- 未实现模块（服务号/企微/外部视频号）：端点存在、出现在文档、返回 `not_implemented`。
- **Why**：保证对外契约完整（25 接口全在 OpenAPI 可见），同时不阻塞已有能力交付。

### D7：URL 一次性标准化 + 可选过渡兼容
全部迁到 `/api/v1/{internal|external}/{platform}/*`。过渡期可在入口加旧路径 → 新路径的兼容映射（design 阶段细化是否需要）。

## Risks / Trade-offs

- [URL 破坏性变更打断现有调用方] → 调用方为内部项目，迁移前通知；过渡期保留旧路径兼容映射。
- [Playwright 采集（视频号/抖音直播/快手内部）资源重、易被风控] → 复用 guardian 断路器 + 限流；Playwright 实例池化、懒加载。
- [占位接口被误认为已实现] → 统一 `40007/not_implemented` 错误码 + OpenAPI 明确标注；`log()` 记录调用。
- [合并后单进程故障域变大，一个平台拖垮全局] → 平台间限流/熔断隔离；全局异常处理器兜底。
- [wx_video_sdk 等迁入 libs 后路径依赖断裂] → design 阶段固化 import 路径与 sys.path 注入方式。

## Migration Plan

1. **搭骨架**：新目录建 `app/core/`、`app/main.py`、`platforms/`、`libs/` 空结构 + 配置。
2. **提取共享层**：迁移并合并 guardian / store / security / middleware / 响应包装。
3. **逐平台迁入**：按 抖音 → B站 → 快手 → 视频号 → 抖音直播 → 公众号 顺序迁移，每个平台迁完即可独立验证。
4. **套规范外壳**：统一 URL、响应格式、错误码、分页；补留桩端点。
5. **验证**：OpenAPI 文档完整性 + 各平台 smoke test。
6. **回滚**：新目录独立，原服务保留不动；出问题切回原服务。

## Open Questions

```

Full source: openspec/changes/unify-collector-api/design.md

## openspec/changes/unify-collector-api/tasks.md

- Source: openspec/changes/unify-collector-api/tasks.md
- Lines: 1-74
- SHA256: f079b3f65d09da0d62a4cb7a67901f6f13b4786cb5df7189674ef19987f17de5

```md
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
```

## openspec/changes/unify-collector-api/specs/account-management/spec.md

- Source: openspec/changes/unify-collector-api/specs/account-management/spec.md
- Lines: 1-72
- SHA256: 64b2fe6621f7c8264e55098012058c6f145b09bed59035e2799b9a64d5e20b8e

```md
## ADDED Requirements

### Requirement: 统一账号注册表
系统 SHALL 维护一个统一的账号注册表（SQLite 持久化，经 Repository 接口隔离存储细节），记录每个账号的 `account_id`、所属平台、账号身份信息、状态、健康度、最近存活时间。账号凭据（Cookie/Token）SHALL 以注册表为单一真相来源，浏览器/采集环境仅作为临时执行环境。

#### Scenario: 导入 Cookie 创建账号
- **WHEN** 通过 API 导入某平台账号 Cookie
- **THEN** 系统 SHALL 生成唯一 `account_id` 并在注册表中创建记录，初始状态为 active

#### Scenario: 凭据单一真相
- **WHEN** 某账号 Cookie 更新
- **THEN** 注册表 SHALL 作为该 Cookie 的唯一权威来源，采集执行时从注册表读取注入

#### Scenario: 跨平台账号隔离
- **WHEN** 不同平台账号使用各自的身份标识（抖音 sec_uid、视频号 finder_username、B站 mid 等）
- **THEN** 注册表 SHALL 以平台无关的 `account_id` 统一定位，平台特定字段独立存储

### Requirement: 账号生命周期状态机
每个账号 SHALL 具有统一状态机，状态包括 active（可用）、cookie_expired（凭据失效）、circuit_broken（熔断中）、relogin_needed（需重新授权）。状态转移 SHALL 由保活引擎与采集结果驱动。

#### Scenario: 掉线检测转失效
- **WHEN** 保活探活或采集发现账号 Cookie 已失效
- **THEN** 账号状态 SHALL 由 active 转为 cookie_expired

#### Scenario: 自动续期恢复
- **WHEN** cookie_expired 账号经保活策略自动续期成功
- **THEN** 账号状态 SHALL 恢复为 active

#### Scenario: 续不动转待人工
- **WHEN** cookie_expired 账号自动续期失败
- **THEN** 账号状态 SHALL 转为 relogin_needed 并进入待人工队列，同时触发告警

#### Scenario: 熔断恢复
- **WHEN** circuit_broken 账号冷却超时
- **THEN** 账号状态 SHALL 恢复为 active

### Requirement: 保活巡检引擎
系统 SHALL 在服务启动时启动单机 async 巡检循环，周期性遍历所有 active 账号并调用其所属平台的保活策略，更新存活时间与健康度。

#### Scenario: 周期巡检
- **WHEN** 巡检周期到达
- **THEN** 引擎 SHALL 遍历所有 active 账号并对每个账号执行对应平台的 keepalive 动作

#### Scenario: 熔断账号跳过
- **WHEN** 巡检遇到处于 circuit_broken 状态的账号
- **THEN** 引擎 SHALL 跳过该账号，不执行保活

#### Scenario: 巡检异常不中断
- **WHEN** 某账号保活过程中抛出异常
- **THEN** 引擎 SHALL 记录该异常并继续巡检其余账号，循环不中断

### Requirement: 平台保活策略
每个平台 SHALL 实现统一的 KeepAliveStrategy 接口，定义该平台如何探活与续期（如视频号心跳、抖音 profile 探活、公众号 token 校验）。

#### Scenario: 平台策略可插拔
- **WHEN** 新增一个平台
- **THEN** 该平台 SHALL 通过实现 KeepAliveStrategy 接口接入保活引擎，无需修改引擎核心代码

#### Scenario: 视频号心跳续期
- **WHEN** 视频号账号巡检到期
- **THEN** 其保活策略 SHALL 调用心跳接口以延长登录态

### Requirement: 账号健康度聚合视图
系统 SHALL 提供账号健康度聚合查询接口，返回各平台账号的在线/失效/熔断/待人工统计，供聚合平台批量监控。

#### Scenario: 批量健康度查询
- **WHEN** 聚合平台查询账号健康度
- **THEN** 系统 SHALL 返回按平台与状态分组的账号计数统计

#### Scenario: 待人工账号列表
- **WHEN** 查询需重新授权的账号
- **THEN** 系统 SHALL 返回所有 relogin_needed 状态的账号列表
```

## openspec/changes/unify-collector-api/specs/platform-bilibili/spec.md

- Source: openspec/changes/unify-collector-api/specs/platform-bilibili/spec.md
- Lines: 1-61
- SHA256: fe009680b459edf6b2b12db4649c543bf546e911adf0b204e6d8d2356c4fb3d6

```md
## ADDED Requirements

> 说明：B站为接口规范文档未要求但现有已实现的平台，作为内部平台完整保留封装，路由归入 `/api/v1/internal/bilibili/*`。

### Requirement: B站扫码登录
系统 SHALL 提供 B站扫码登录能力，生成二维码并轮询扫码状态，登录成功后纳入账号注册表。

#### Scenario: 生成二维码
- **WHEN** 调用 B站登录二维码端点
- **THEN** 系统 SHALL 返回 qrcode_key 与扫码 URL/图片

#### Scenario: 轮询登录确认
- **WHEN** 轮询扫码状态且用户已确认
- **THEN** 系统 SHALL 保存 Cookie、生成账号并返回登录成功

### Requirement: B站用户信息
系统 SHALL 提供当前登录用户与指定用户公开信息采集。

#### Scenario: 获取用户信息
- **WHEN** 调用用户信息端点并传入 mid
- **THEN** 系统 SHALL 返回 mid、昵称、头像、等级、签名、关注/粉丝数

### Requirement: B站视频列表与详情
系统 SHALL 提供 UP 主投稿视频列表与单视频详情（含三连数据、分P、字幕列表、标签、评论数）采集。

#### Scenario: 获取投稿列表
- **WHEN** 调用用户投稿列表端点并传入 mid
- **THEN** 系统 SHALL 返回视频列表，含播放/弹幕/收藏等数据，支持分页

#### Scenario: 获取视频详情
- **WHEN** 调用视频详情端点并传入 bvid
- **THEN** 系统 SHALL 返回三连统计、分P、字幕列表、标签、评论数

### Requirement: B站搜索
系统 SHALL 提供视频搜索与用户搜索。

#### Scenario: 搜索视频
- **WHEN** 调用视频搜索端点并传入关键词
- **THEN** 系统 SHALL 返回匹配视频列表，支持分页

#### Scenario: 搜索用户
- **WHEN** 调用用户搜索端点并传入昵称
- **THEN** 系统 SHALL 返回匹配 UP 主列表（mid、昵称、粉丝数等）

### Requirement: B站下载地址与字幕
系统 SHALL 提供视频下载地址（单分P与全分P）与字幕内容采集。

#### Scenario: 获取下载地址
- **WHEN** 调用下载地址端点并传入 bvid
- **THEN** 系统 SHALL 返回各清晰度视频流与音频流地址

#### Scenario: 获取字幕
- **WHEN** 调用字幕端点并传入 bvid
- **THEN** 系统 SHALL 返回字幕语言列表与字幕行内容

### Requirement: B站热门与推荐
系统 SHALL 保留热门视频、相关推荐、热门系列采集能力。

#### Scenario: 获取热门视频
- **WHEN** 调用热门视频端点
- **THEN** 系统 SHALL 返回热门视频列表
```

## openspec/changes/unify-collector-api/specs/platform-douyin-live/spec.md

- Source: openspec/changes/unify-collector-api/specs/platform-douyin-live/spec.md
- Lines: 1-30
- SHA256: ba9fc37d84b0711128a7de9c803c8b13ed6d63a75cc08bdfcf60e3ba148ddbe8

```md
## ADDED Requirements

### Requirement: 抖音直播列表（内部）
系统 SHALL 提供抖音历史直播记录列表采集，返回直播 ID、标题、创建/开播/结束时间、直播间地址、状态、封面。

#### Scenario: 获取直播列表
- **WHEN** 携带有效 `account_id` 调用 `/api/v1/internal/douyin-live/live-list`
- **THEN** 系统 SHALL 返回该账号历史直播列表，支持游标分页

### Requirement: 抖音单场直播详情（内部）
系统 SHALL 提供抖音单场直播详细数据采集，返回观看人次、峰值在线、互动数、点赞、评论、分享、新增粉丝、礼物总价值、平均观看时长等。

#### Scenario: 获取直播详情
- **WHEN** 携带 `account_id` 与直播标识调用 `/api/v1/internal/douyin-live/live-stats`
- **THEN** 系统 SHALL 返回该场直播的观看人次、峰值在线、互动、礼物金额等数据

#### Scenario: 增强字段保留
- **WHEN** 采集单场直播详情
- **THEN** 系统 SHALL 在文档要求字段之外保留现有增强字段（音浪收入、平均/进房在线、进房率、送礼率、曝光人数、加粉丝团人数、送礼人数、预计收入）

### Requirement: 抖音直播采集走 Playwright 单浏览器
抖音直播数据采集 SHALL 通过单 Chromium + 按需 context 模式执行，浏览器懒加载、崩溃自愈，Cookie 从账号注册表注入。

#### Scenario: 懒加载浏览器
- **WHEN** 首个抖音直播采集请求到达
- **THEN** 系统 SHALL 在此时启动浏览器，之后复用同一浏览器进程

#### Scenario: context 用后销毁
- **WHEN** 一次直播采集完成
- **THEN** 该次采集使用的 browser context SHALL 被销毁，不泄漏
```

## openspec/changes/unify-collector-api/specs/platform-douyin/spec.md

- Source: openspec/changes/unify-collector-api/specs/platform-douyin/spec.md
- Lines: 1-58
- SHA256: 25421542f269da82e9f1c707f63ded95cb87591a9c6b1d9fbf9fd6b7329009d7

```md
## ADDED Requirements

### Requirement: 抖音视频列表（内部）
系统 SHALL 提供抖音账号已发布视频列表采集，返回视频 ID、标题、发布时间、封面、时长、播放/点赞/评论/分享/收藏数。

#### Scenario: 获取视频列表
- **WHEN** 携带有效 `account_id` 调用 `/api/v1/internal/douyin/video-list`
- **THEN** 系统 SHALL 返回该账号视频列表，含播放/点赞/评论/分享/收藏统计，支持游标分页

### Requirement: 抖音视频详情（内部）
系统 SHALL 提供抖音单条视频详细数据采集，返回播放、点赞、转发、评论、收藏数。

#### Scenario: 获取视频详情
- **WHEN** 携带 `account_id` 与视频标识调用 `/api/v1/internal/douyin/video-stats`
- **THEN** 系统 SHALL 返回该视频的播放/点赞/转发/评论/收藏数据

### Requirement: 抖音粉丝列表（内部）
系统 SHALL 提供抖音账号粉丝列表采集，返回粉丝身份与基础统计。

#### Scenario: 获取粉丝列表
- **WHEN** 携带 `account_id` 调用 `/api/v1/internal/douyin/follower-list`
- **THEN** 系统 SHALL 返回粉丝列表，支持游标分页

### Requirement: 抖音粉丝统计（内部，受限）
抖音 follower-stats 的粉丝总数 SHALL 可采集；当日新增粉丝数与当日掉粉数依赖创作者后台数据通道，当前 SHALL 作为受限指标返回 501 + 说明。

#### Scenario: 当日新增/掉粉受限
- **WHEN** 调用 `/api/v1/internal/douyin/follower-stats` 请求当日新增/掉粉
- **THEN** SHALL 返回 HTTP 501 / code 40007，message 说明依赖后台通道未接入

### Requirement: 抖音视频解析（外部）
系统 SHALL 提供根据抖音短视频 URL 解析视频元数据，无需登录。

#### Scenario: 解析视频 URL
- **WHEN** 调用 `/api/v1/external/douyin/parse-video` 并传入视频 URL
- **THEN** 系统 SHALL 返回视频 ID、标题、描述、作者、发布时间、封面、时长、音乐等元数据

### Requirement: 抖音视频下载地址（外部）
系统 SHALL 提供根据抖音短视频 URL 获取无水印下载地址。

#### Scenario: 获取下载地址
- **WHEN** 调用 `/api/v1/external/douyin/video-download` 并传入视频 URL
- **THEN** 系统 SHALL 返回无水印下载直链、文件大小、时长、分辨率、格式

### Requirement: 抖音增强能力保留
系统 SHALL 保留现有的抖音用户资料、视频统计汇总、关注列表采集能力。

#### Scenario: 用户资料
- **WHEN** 调用账号资料端点
- **THEN** 系统 SHALL 返回昵称、粉丝数、关注数、作品数、获赞数、签名、IP 归属

#### Scenario: 视频统计汇总
- **WHEN** 调用视频统计汇总端点
- **THEN** 系统 SHALL 返回多页视频累计的播放/点赞/评论/分享/收藏数及均值

#### Scenario: 关注列表
- **WHEN** 调用关注列表端点
- **THEN** 系统 SHALL 返回该账号关注的用户列表
```

## openspec/changes/unify-collector-api/specs/platform-kuaishou/spec.md

- Source: openspec/changes/unify-collector-api/specs/platform-kuaishou/spec.md
- Lines: 1-54
- SHA256: 285f35dd7b66d60d2f408d1d14215bfbb258404ab77c6f4f0ba80893f71b0535

```md
## ADDED Requirements

### Requirement: 快手视频解析（外部）
系统 SHALL 提供根据快手视频 URL 解析视频元数据 + 无水印源 + 互动数据，无需登录。

#### Scenario: 解析视频
- **WHEN** 调用 `/api/v1/external/kuaishou/parse-video` 并传入分享 URL
- **THEN** 系统 SHALL 返回视频 ID、标题、作者、发布时间、封面、时长、播放/点赞/分享/评论/收藏数

### Requirement: 快手视频下载地址（外部）
系统 SHALL 提供根据快手视频 URL 获取无水印下载地址。

#### Scenario: 获取下载地址
- **WHEN** 调用 `/api/v1/external/kuaishou/video-download` 并传入视频 URL
- **THEN** 系统 SHALL 返回无水印下载直链、文件大小、时长、分辨率、格式

### Requirement: 快手视频搜索（外部）
系统 SHALL 提供根据关键字搜索快手视频列表。

#### Scenario: 关键字搜索
- **WHEN** 调用 `/api/v1/external/kuaishou/search-video` 并传入关键字
- **THEN** 系统 SHALL 返回匹配视频列表，支持游标分页

### Requirement: 快手用户作品列表（外部）
系统 SHALL 提供分页获取指定快手用户的作品列表。

#### Scenario: 获取用户作品
- **WHEN** 调用 `/api/v1/external/kuaishou/user-videos` 并传入用户 ID
- **THEN** 系统 SHALL 返回该用户作品列表，支持游标分页

### Requirement: 快手粉丝统计（内部）
系统 SHALL 提供快手创作者粉丝总数、点赞数等统计采集。

#### Scenario: 获取粉丝统计
- **WHEN** 携带有效 `account_id` 调用 `/api/v1/internal/kuaishou/follower-stats`
- **THEN** 系统 SHALL 返回粉丝总数、点赞数、关注数等统计

### Requirement: 快手粉丝列表（内部）
系统 SHALL 提供快手粉丝列表采集端点。

#### Scenario: 获取粉丝列表
- **WHEN** 携带 `account_id` 调用 `/api/v1/internal/kuaishou/follower-list`
- **THEN** 系统 SHALL 返回粉丝列表/画像数据；若平台不提供则返回受限说明

### Requirement: 快手作品列表与详情（内部）
系统 SHALL 提供快手创作者作品列表与单条作品详细数据采集。

#### Scenario: 获取作品列表
- **WHEN** 携带 `account_id` 调用 `/api/v1/internal/kuaishou/video-list`
- **THEN** 系统 SHALL 返回作品列表，含播放/点赞/评论/分享数据

#### Scenario: 获取作品详情
- **WHEN** 携带 `account_id` 与作品标识调用 `/api/v1/internal/kuaishou/video-stats`
- **THEN** 系统 SHALL 返回该作品播放/点赞/转发/评论/收藏数据
```

## openspec/changes/unify-collector-api/specs/platform-wechat-channels/spec.md

- Source: openspec/changes/unify-collector-api/specs/platform-wechat-channels/spec.md
- Lines: 1-47
- SHA256: 68a010d787b10f93a189d44bfb0a67d3835203c6c04c3b5b3025ee6f7f8f9573

```md
## ADDED Requirements

### Requirement: 视频号粉丝统计（内部）
系统 SHALL 提供视频号粉丝统计采集，返回粉丝总数等指标。当日新增/掉粉若依赖创作者后台通道无法获取，SHALL 作为受限指标处理。

#### Scenario: 获取粉丝统计
- **WHEN** 携带有效 `account_id` 调用 `/api/v1/internal/wechat-channels/follower-stats`
- **THEN** 系统 SHALL 返回可采集的粉丝统计指标；不可采集的指标返回受限说明

### Requirement: 视频号粉丝列表（内部）
系统 SHALL 提供视频号粉丝列表采集端点。

#### Scenario: 获取粉丝列表
- **WHEN** 携带 `account_id` 调用 `/api/v1/internal/wechat-channels/follower-list`
- **THEN** 系统 SHALL 返回粉丝列表，支持游标分页；若平台不提供该数据则返回受限说明

### Requirement: 视频号短视频列表（内部）
系统 SHALL 提供视频号已发布短视频列表采集，返回视频 ID、标题、描述、发布时间、播放页链接、封面、时长、对象 ID。

#### Scenario: 获取视频列表
- **WHEN** 携带 `account_id` 调用 `/api/v1/internal/wechat-channels/video-list`
- **THEN** 系统 SHALL 返回该账号短视频列表，含阅读/点赞/收藏/评论/转发数据

### Requirement: 视频号短视频详情（内部）
系统 SHALL 提供视频号单条短视频详细数据采集，返回播放、点赞、转发、评论、收藏数。

#### Scenario: 获取视频详情
- **WHEN** 携带 `account_id` 与视频标识调用 `/api/v1/internal/wechat-channels/video-stats`
- **THEN** 系统 SHALL 返回该视频的播放/点赞/转发/评论/收藏数据及评论列表

### Requirement: 视频号增强能力保留
系统 SHALL 保留现有视频号直播数据采集能力（直播回放列表、直播日汇总、粉丝趋势、单场历史统计）与账号统计汇总。

#### Scenario: 直播日汇总
- **WHEN** 调用直播日汇总端点
- **THEN** 系统 SHALL 返回直播场次、观看、新增关注、热度、GMV 等日维度数据

#### Scenario: 粉丝趋势
- **WHEN** 调用直播粉丝趋势端点
- **THEN** 系统 SHALL 返回新增/流失/净增/总量及按渠道分组的粉丝数据

### Requirement: 视频号采集走 SDK + Playwright + 保活心跳
视频号数据采集 SHALL 复用 wx_video_sdk，登录态保活 SHALL 通过心跳接口续期，浏览器操作走单 Chromium + 按需 context。

#### Scenario: 心跳保活续期
- **WHEN** 视频号账号巡检到期
- **THEN** 保活策略 SHALL 调用 SDK 心跳接口延长登录态，更新存活时间
```

## openspec/changes/unify-collector-api/specs/platform-wechat-mp/spec.md

- Source: openspec/changes/unify-collector-api/specs/platform-wechat-mp/spec.md
- Lines: 1-55
- SHA256: 449259e1f790cb40e7cb2b911377201e86004478e7db06079c007cb5a2115c4d

```md
## ADDED Requirements

### Requirement: 公众号文章列表（内部）
系统 SHALL 提供微信公众号已发布文章列表采集，返回文章 ID、标题、作者、发布时间、文章链接、封面、摘要。

#### Scenario: 获取文章列表
- **WHEN** 携带有效 `account_id` 调用 `/api/v1/internal/wechat-mp/article-list`
- **THEN** 系统 SHALL 返回该公众号文章列表，支持 Offset 分页

### Requirement: 公众号粉丝统计与列表（内部，受限）
公众号粉丝总数、当日新增/掉粉、粉丝列表依赖公众号后台/官方接口，当前 web 通道无法获取，SHALL 作为受限端点处理。

#### Scenario: 粉丝统计受限
- **WHEN** 调用 `/api/v1/internal/wechat-mp/follower-stats`
- **THEN** SHALL 返回 HTTP 501 / code 40007，message 说明公众号粉丝数据依赖后台/官方通道未接入

#### Scenario: 粉丝列表受限
- **WHEN** 调用 `/api/v1/internal/wechat-mp/follower-list`
- **THEN** SHALL 返回 HTTP 501 / code 40007 + 说明

### Requirement: 公众号文章详情数据（内部，受限）
文章阅读量、点赞、转发、评论、收藏等统计依赖公众号后台数据，当前 web 通道无法获取，SHALL 作为受限端点处理。

#### Scenario: 文章统计受限
- **WHEN** 调用 `/api/v1/internal/wechat-mp/article-stats` 请求阅读量等
- **THEN** SHALL 返回 HTTP 501 / code 40007，message 说明依赖后台通道未接入

### Requirement: 公众号增强能力保留
系统 SHALL 保留现有公众号搜索、文章正文采集（纯文本+结构化内容块+图片）、批量采集与任务追踪能力。

#### Scenario: 公众号搜索
- **WHEN** 调用公众号搜索端点
- **THEN** 系统 SHALL 返回匹配的公众号列表（fakeid、昵称、别名、头像）

#### Scenario: 文章正文采集
- **WHEN** 调用文章下载端点并传入文章 URL
- **THEN** 系统 SHALL 返回标题、作者、发布时间、摘要、正文纯文本、结构化内容块、图片列表

#### Scenario: 批量采集任务
- **WHEN** 发起公众号批量采集
- **THEN** 系统 SHALL 创建任务、逐篇采集正文并支持任务状态查询

### Requirement: 公众号文章数据用 SQLite 存储
公众号采集的文章数据 SHALL 存入 SqliteStore，支持按公众号筛选与分页查询。

#### Scenario: 文章入库与查询
- **WHEN** 采集的文章写入 SqliteStore
- **THEN** 文章 SHALL 可按公众号名称筛选并分页查询，重复文章按唯一键去重

### Requirement: 公众号严格限速保活
公众号采集 SHALL 使用严格限速（默认每分钟不超过 6 次）+ 随机抖动 + 频控冷却，避免触发微信风控。

#### Scenario: 频控冷却
- **WHEN** 公众号采集触发频控
- **THEN** 系统 SHALL 标记该公众号冷却，冷却期内拒绝请求
```

## openspec/changes/unify-collector-api/specs/shared-infrastructure/spec.md

- Source: openspec/changes/unify-collector-api/specs/shared-infrastructure/spec.md
- Lines: 1-87
- SHA256: 0e47a4381324aac4470597439b467eb3d233fb0b96be65f182d96c04c13ae0cd

[TRUNCATED]

```md
## ADDED Requirements

### Requirement: 统一响应格式
所有 API 端点 SHALL 返回统一信封格式 `{code, message, data, request_id, timestamp}`，其中 `code` 为业务状态码（0 表示成功），`request_id` 为请求追踪 ID，`timestamp` 为服务器响应时间戳（毫秒）。

#### Scenario: 成功响应
- **WHEN** 任一端点成功处理请求
- **THEN** 返回体 SHALL 包含 `code=0`、`message="success"`、`data` 为业务数据、非空 `request_id`、毫秒级 `timestamp`

#### Scenario: 业务数据作为 data 字段
- **WHEN** 端点返回平台数据（如视频列表）
- **THEN** 平台数据 SHALL 位于 `data` 字段内，外层信封字段不被业务数据覆盖

### Requirement: 错误码与 HTTP 状态码双信道
系统 SHALL 同时设置 HTTP 状态码与业务 `code`：HTTP 状态码表达基础设施级处理语义，业务 `code` 遵循接口规范文档（40001~40008）。

#### Scenario: 参数错误
- **WHEN** 请求缺少必填参数或格式错误
- **THEN** HTTP 状态码 SHALL 为 400，业务 `code` SHALL 为 40001

#### Scenario: 认证失败
- **WHEN** Bearer Token 无效或缺失
- **THEN** HTTP 状态码 SHALL 为 401，业务 `code` SHALL 为 40002

#### Scenario: 频率超限
- **WHEN** 请求触发限流
- **THEN** HTTP 状态码 SHALL 为 429，业务 `code` SHALL 为 40005

#### Scenario: 上游平台失败
- **WHEN** 上游平台返回错误、Cookie 失效或账号熔断
- **THEN** HTTP 状态码 SHALL 为 502，业务 `code` SHALL 为 40007

#### Scenario: 上游超时
- **WHEN** 上游平台请求超时
- **THEN** HTTP 状态码 SHALL 为 504，业务 `code` SHALL 为 40008

#### Scenario: 我方服务器内部错误
- **WHEN** 服务自身代码抛出未预期异常
- **THEN** HTTP 状态码 SHALL 为 500，业务 `code` SHALL 为 40006

### Requirement: 请求追踪 ID 注入
系统 SHALL 为每个请求注入唯一 `request_id`，并在响应信封与日志中保持一致。

#### Scenario: request_id 一致性
- **WHEN** 一个请求被处理并产生日志
- **THEN** 响应体中的 `request_id` SHALL 与该请求日志中的 `request_id` 相同

### Requirement: 限流与熔断机制
系统 SHALL 提供账号级与全局级滑动窗口限流，以及账号级断路器（连续失败触发熔断、冷却后自动恢复），各平台 SHALL 能以自身阈值参数实例化限流器（共享类、不共享状态）。

#### Scenario: 账号级限流拦截
- **WHEN** 某账号在窗口期内请求数超过其平台阈值
- **THEN** 该账号后续请求 SHALL 被拒绝并返回 40005，其他账号不受影响

#### Scenario: 断路器熔断
- **WHEN** 某账号连续失败达到阈值
- **THEN** 该账号 SHALL 进入熔断状态，熔断期内请求被拒绝

#### Scenario: 熔断自动恢复
- **WHEN** 熔断冷却时间到期
- **THEN** 该账号 SHALL 自动恢复可用，失败计数清零

#### Scenario: 平台独立阈值
- **WHEN** 微信公众号（6/min）与抖音（10/min）同时运行
- **THEN** 两平台的限流配额 SHALL 互相独立，不互相拖累

### Requirement: 双后端存储
系统 SHALL 提供 JsonStore（文件锁 + 原子写，用于凭据/配置）与 SqliteStore（用于业务数据与账号注册表）两种存储后端，供各平台按数据特性选用。

#### Scenario: JSON 存储并发安全
- **WHEN** 多个请求并发读写同一 JSON 存储
- **THEN** 写入 SHALL 原子完成，不产生损坏或部分写入

#### Scenario: SQLite 业务数据查询
- **WHEN** 公众号文章数据写入 SqliteStore 后被分页查询
- **THEN** 查询 SHALL 返回正确分页结果

### Requirement: 对外认证
系统 SHALL 通过中间件校验对外调用方的 `Authorization: Bearer {token}` 与 `X-App-Id`；对内采集层调用上游平台使用 Cookie/平台凭据，两层互不耦合。

```

Full source: openspec/changes/unify-collector-api/specs/shared-infrastructure/spec.md

## openspec/changes/unify-collector-api/specs/unified-routing/spec.md

- Source: openspec/changes/unify-collector-api/specs/unified-routing/spec.md
- Lines: 1-67
- SHA256: 62b2934bb7d604ae23c57f169b26099ab214c5ed75e2c563b30e9163719f63b7

```md
## ADDED Requirements

### Requirement: 统一路由结构
所有端点 SHALL 遵循 `/api/v1/{internal|external}/{platform}/*` 路由结构，其中 `internal` 为自有账号数据采集、`external` 为外部竞品数据采集，`platform` 为接口规范文档 6.1 数据字典定义的平台标识。

#### Scenario: 内部采集路由
- **WHEN** 调用抖音内部视频列表
- **THEN** 路径 SHALL 为 `/api/v1/internal/douyin/video-list`

#### Scenario: 外部采集路由
- **WHEN** 调用抖音外部视频解析
- **THEN** 路径 SHALL 为 `/api/v1/external/douyin/parse-video`

#### Scenario: 平台模块挂载
- **WHEN** 一个平台模块被加入系统
- **THEN** 该模块 SHALL 通过暴露 router 被顶层路由聚合挂载，路径前缀自动归入对应 internal/external 分类

### Requirement: 账号定位与认证分离
内部采集端点 SHALL 使用 `account_id` 定位目标账号（指向账号注册表中的具体账号）；调用方认证使用 Bearer Token + X-App-Id（通用请求头）；`app_id`/`open_id` 作为预留参数标注在 OpenAPI 中，当前不参与实际数据通道。

#### Scenario: account_id 定位账号
- **WHEN** 内部端点携带 `account_id`
- **THEN** 系统 SHALL 使用该 account_id 从注册表取对应账号 Cookie 执行采集

#### Scenario: 预留参数标注
- **WHEN** 查看 OpenAPI 文档中内部端点
- **THEN** `app_id`/`open_id` 参数 SHALL 被标注为"预留，当前未启用"

### Requirement: 分页规范
列表类端点 SHALL 支持游标分页（cursor + has_more）或 Offset 分页（page + page_size + total_pages），响应中包含 `total` 与对应分页字段。

#### Scenario: 游标分页
- **WHEN** 调用支持游标分页的列表端点
- **THEN** 响应 data SHALL 包含 `total`、`cursor`、`has_more`、`items`

#### Scenario: Offset 分页
- **WHEN** 调用支持 Offset 分页的列表端点
- **THEN** 响应 data SHALL 包含 `total`、`page`、`page_size`、`total_pages`、`items`

### Requirement: 留桩端点行为
本次未实现的模块（服务号、企业微信、外部视频号搜索）SHALL 提供占位端点：端点存在并出现在 OpenAPI 文档中，调用时返回 HTTP 501 / code 40007，message 明确标注"功能未实现"。

#### Scenario: 留桩端点可见
- **WHEN** 查看 OpenAPI 文档
- **THEN** 服务号/企业微信/外部视频号搜索端点 SHALL 全部可见，summary 标注 "[未实现]"

#### Scenario: 留桩端点调用
- **WHEN** 调用一个留桩端点
- **THEN** SHALL 返回 HTTP 501 / code 40007 / message 包含"功能未实现"

### Requirement: 受限端点行为
依赖创作者后台数据通道但当前 web/Cookie 通道无法获取的指标（如抖音当日新增/掉粉、公众号文章阅读量），其端点 SHALL 返回 HTTP 501 / code 40007，message 明确说明依赖的后台数据通道未接入，OpenAPI summary 标注 "[受限-依赖后台通道]"。

#### Scenario: 受限指标返回说明
- **WHEN** 调用抖音 follower-stats 的当日新增/掉粉指标
- **THEN** SHALL 返回 HTTP 501 / code 40007 / message 说明"该指标依赖创作者后台数据通道，当前未接入"

#### Scenario: 受限与运行时失败区分
- **WHEN** 对比受限端点（结构性做不到）与运行时上游失败（临时性）
- **THEN** 受限端点 SHALL 返回 501，运行时上游失败 SHALL 返回 502，message 措辞不同以便调用方区分是否值得重试

### Requirement: OpenAPI 契约完整性
系统 SHALL 在 OpenAPI 文档中暴露接口规范文档附录索引表的全部 25 个接口（含留桩），以及现有已实现的增强接口。

#### Scenario: 25 接口全可见
- **WHEN** 核对 OpenAPI 文档与接口规范文档附录 A 索引表
- **THEN** 25 个文档接口 SHALL 全部在 OpenAPI 中可见
```

