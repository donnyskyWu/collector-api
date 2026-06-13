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
