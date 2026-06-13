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

#### Scenario: 合法 Token 通过
- **WHEN** 请求携带有效 Bearer Token 与 X-App-Id
- **THEN** 请求 SHALL 通过认证进入业务处理

#### Scenario: 缺失 Token 拒绝
- **WHEN** 请求未携带 Bearer Token
- **THEN** SHALL 返回 HTTP 401 / code 40002
