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
