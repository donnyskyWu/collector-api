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
