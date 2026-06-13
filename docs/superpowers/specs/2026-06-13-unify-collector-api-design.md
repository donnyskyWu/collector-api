---
comet_change: unify-collector-api
role: technical-design
canonical_spec: openspec
archived-with: 2026-06-13-unify-collector-api
status: final
---

# unify-collector-api 技术设计文档

> 本文档为技术实现设计，需求契约的唯一真相来源是 OpenSpec（`openspec/changes/unify-collector-api/`）。本文档不重新定义需求，仅记录“如何实现”。

## 内核

一个 FastAPI 进程，薄共享层 + 厚平台模块，把「数百账号 × 多平台的 Cookie 矩阵保活」作为系统核心，套上《自媒体运营平台 API 规范文档 v1.0》的对外契约。

## 架构总览

```
app/main.py                FastAPI + lifespan(启动保活巡检) + 中间件链
中间件链                   RequestId注入 → APIAuth(Bearer+X-App-Id) → 日志/统计
                          → 端点 → ApiResponse[T]包装 → ApiError全局handler
app/core/                 共享基础设施（薄·共享类不共享状态）
  response.py             ApiResponse[T] 泛型 envelope
  exceptions.py           ApiError 体系 + 错误码→HTTP 映射
  guardian.py             SlidingWindow + CircuitBreaker + RateLimiter
  store.py                JsonStore + SqliteStore
  security.py             对外 Token 认证中间件
  account/                ★账号生命周期框架（系统核心）
    registry.py           账号注册表（SQLite, 经 Repository）
    repository.py         存储隔离层
    patrol.py             单机 async 巡检循环
    strategy.py           KeepAliveStrategy 接口
platforms/                平台模块（厚·自包含）
  <平台>/                 router.py + models.py + client.py + keepalive.py
libs/wx_video_sdk         视频号 SDK（平移迁入）
Playwright 层             单 Chromium + 按需 context + 懒加载 + 崩溃自愈
```

## 关键技术决策

### D1 统一响应：ApiResponse[T] 泛型 response_model
端点返回 `ApiResponse[VideoListResponse]`，OpenAPI 文档准确显示外层信封。`request_id`/`timestamp` 由构造函数注入，端点只管 `data`。复用快手/抖音直播已有的 envelope 模式。
- 备选：中间件拦截包装（OpenAPI schema 缺外壳，否决）。

### D2 错误码：HTTP 与 body code 双信道
HTTP 状态码服务基础设施（重试/健康检查/鉴权），body `code` 忠于文档。5xx 段按失败归属修正：上游平台问题用 502（非文档的 503）、超时 504、留桩 501、我方 bug 才 500。业务 `code`（40006/40007/40008）完全遵循文档。
- 第一性：状态码给机器、业务码给人，谁都不越位。502/504 让负载均衡健康检查与告警能正确归因（上游抽风 ≠ 我方故障）。

### D3 guardian：同步核心 + 端点层 run_in_threadpool
guardian 状态（窗口时间戳、失败计数）是纯内存+锁，本质同步。采集 IO（requests/curl_cffi/playwright-sync）阻塞，连同 guardian.wait 的 sleep 一起丢进线程池，不阻塞事件循环。现有同步采集代码零改动迁入。
- 备选：guardian 全 async（底层 IO 仍阻塞，治标不治本，否决）。

### D4 占位/留桩：三分法
① 留桩未实现（服务号/企微/外部视频号搜索）→ HTTP 501 + OpenAPI 标注 `[未实现]`。② 受限（抖音当日新增掉粉、公众号阅读量）→ HTTP 501 + 标注 `[受限-依赖后台通道]` + message 说明缺哪个数据源。③ 运行时上游失败 → HTTP 502。业务 `code` 统一 40007，靠 HTTP 状态 + message 区分（调用方据此判断是否值得重试）。

### D5 账号模型：统一生命周期框架 + 平台策略
共享账号生命周期状态机（active / cookie_expired / circuit_broken / relogin_needed）、巡检调度、SQLite 注册表、健康度视图；平台实现各自的 `KeepAliveStrategy`（怎么续命）与凭据模型。共享框架/机制，不强行统一凭据内容。
- 第一性：矩阵运营产生了真正的跨平台共性（统一状态/巡检/告警/健康视图/批量管理），但 credential 内容仍平台相关。

### D6 保活引擎：混合策略 + 单机 async 巡检
启动时 lifespan 拉起单机 async 巡检循环，周期遍历 active 账号调各平台 keepalive。能自动续的自动续；续不动的转 relogin_needed、进待人工队列、触发告警。Cookie 单一真相在 SQLite，浏览器/采集仅临时执行环境。

### D7 认证定位：Bearer 认证 + account_id 定位 + app_id 预留
对外认证用文档通用头 `Authorization: Bearer {token}` + `X-App-Id`；账号定位用 `account_id`（指向注册表中具体账号，匹配 Cookie 池现实）；`app_id`/`open_id` 作为预留参数标注在 OpenAPI。
- 第一性：文档的通用头才是认证层，query 里的 app_id/open_id 实为账号定位层，用 account_id 诚实表达 Cookie 池模式。

### D8 Playwright：单 Chromium + 按需 context + 懒加载 + 崩溃自愈
一个浏览器进程承载多个轻量 context（账号隔离单元），采集时临时开 context 注入 Cookie、用完即销毁。首个采集请求才 launch（懒加载），之后常驻复用，进程崩溃自动重启。数百账号下内存可控（约 1 浏览器 + 少量活跃 context）。
- 第一性：浏览器进程是可复用重资源，context 才是隔离单元；采集是慢 IO 低并发（guardian 已限速），无需浏览器池。

### D9 扩展边界：现在不引入复杂设计
仅保留 Repository 接口隔离存储（好习惯，非为分布式）。不引入 Redis/PG/消息队列/多 worker 协调/账号分片。巡检就是进程内一个 async 循环扫全部账号。需要扩展时再做。

## 数据流（典型内部采集请求）

```
调用方 ──Bearer+X-App-Id+account_id──▶ APIAuth中间件 校验
  ▶ 端点(async) ──await run_in_threadpool──▶ 平台client(同步)
       ├─ guardian.acquire(account_id)  限流/熔断检查（含拟人 sleep，在 worker 线程）
       ├─ registry 取 account_id 的 Cookie 注入
       ├─ requests / Playwright(单浏览器按需context) 调上游
       └─ 字段映射 → 平台 model
  ◀ ApiResponse[T] 包装(注入 request_id/timestamp) ◀ 返回 data
异常 ──▶ ApiError 全局 handler ──▶ (正确HTTP状态码 + 文档code + message)
```

## 测试策略

```
共享层(core)      单元：guardian 限流/熔断时序、ApiResponse 包装、错误码映射、Repository CRUD
账号框架          单元：状态机转移、巡检调度（mock KeepAliveStrategy）
平台 client       契约：mock 上游 HTTP/Playwright 响应，验证字段映射对齐文档
端点              集成：TestClient 验证统一响应格式、认证、留桩端点返回 501
OpenAPI 完整性    自动化核对：文档附录 25 个接口全部可见
```
迁移顺序保证每个平台迁完即可独立 smoke test。

## 迁移顺序（按依赖与风险从低到高）

```
阶段0 骨架 + 共享层(core) + 账号框架(account 接口)
阶段1 抖音（纯 requests，验证整套骨架）
阶段2 B站（纯 requests，验证多平台共存 + 扫码登录纳管）
阶段3 快手（外部 http + 内部 Playwright，引入浏览器层）
阶段4 抖音直播（纯 Playwright，验证浏览器层稳定性）
阶段5 视频号（Playwright + wx_video_sdk + 心跳保活，压测保活引擎）
阶段6 公众号（SQLite 文章存储 + 严格限速，验证 SqliteStore）
阶段7 留桩(服务号/企微/外部视频号) + OpenAPI 25 接口核对
```

## 风险与缓解

| 风险 | 缓解 |
|------|------|
| 数百账号 Cookie 掉线 | 保活巡检自动续期 + 失效转待人工队列 + 告警 |
| Playwright 资源重/被风控 | 单浏览器按需 context + guardian 限速 + 崩溃自愈 |
| async 端点被同步 sleep 阻塞 | 采集整体走 run_in_threadpool |
| URL 破坏性变更 | 调用方为内部项目，迁移前通知；过渡期可加旧→新映射 |
| 单进程故障域大 | 平台间限流/熔断隔离 + 全局异常兜底 |
| wx_video_sdk 迁入路径断裂 | 固化 libs import 路径与 sys.path 注入 |

## 与 OpenSpec 的关系

- 需求/验收场景的唯一真相：`openspec/changes/unify-collector-api/specs/*/spec.md`（9 个 capability）。
- 本次设计新增 capability `account-management`（已回写 proposal）。
- 本文档仅记录技术实现决策，不复制需求条目。
