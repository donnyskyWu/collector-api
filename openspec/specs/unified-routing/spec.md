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
