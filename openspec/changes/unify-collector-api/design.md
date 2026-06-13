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

- 过渡期是否需要旧 URL 兼容映射？还是直接切？（待 design 阶段与调用方确认）
- B站/快手在文档 6.1 数据字典里无平台标识，挂 `internal` 还是单列？（倾向 `internal/bilibili`、`internal|external/kuaishou`）
- 抖音「视频号直播」与「抖音直播」的单场 `live-stats` 字段差异如何在统一 model 下兼容？（design 阶段定 schema）
- 占位接口用 `40007`（服务不可用）还是新增 `not_implemented` 语义码？（倾向复用 40007 + message 区分）
