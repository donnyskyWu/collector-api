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
