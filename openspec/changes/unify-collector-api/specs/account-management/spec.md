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
