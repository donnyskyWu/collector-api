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
