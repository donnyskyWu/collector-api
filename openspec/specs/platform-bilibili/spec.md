## ADDED Requirements

> 说明：B站为接口规范文档未要求但现有已实现的平台，作为内部平台完整保留封装，路由归入 `/api/v1/internal/bilibili/*`。

### Requirement: B站扫码登录
系统 SHALL 提供 B站扫码登录能力，生成二维码并轮询扫码状态，登录成功后纳入账号注册表。

#### Scenario: 生成二维码
- **WHEN** 调用 B站登录二维码端点
- **THEN** 系统 SHALL 返回 qrcode_key 与扫码 URL/图片

#### Scenario: 轮询登录确认
- **WHEN** 轮询扫码状态且用户已确认
- **THEN** 系统 SHALL 保存 Cookie、生成账号并返回登录成功

### Requirement: B站用户信息
系统 SHALL 提供当前登录用户与指定用户公开信息采集。

#### Scenario: 获取用户信息
- **WHEN** 调用用户信息端点并传入 mid
- **THEN** 系统 SHALL 返回 mid、昵称、头像、等级、签名、关注/粉丝数

### Requirement: B站视频列表与详情
系统 SHALL 提供 UP 主投稿视频列表与单视频详情（含三连数据、分P、字幕列表、标签、评论数）采集。

#### Scenario: 获取投稿列表
- **WHEN** 调用用户投稿列表端点并传入 mid
- **THEN** 系统 SHALL 返回视频列表，含播放/弹幕/收藏等数据，支持分页

#### Scenario: 获取视频详情
- **WHEN** 调用视频详情端点并传入 bvid
- **THEN** 系统 SHALL 返回三连统计、分P、字幕列表、标签、评论数

### Requirement: B站搜索
系统 SHALL 提供视频搜索与用户搜索。

#### Scenario: 搜索视频
- **WHEN** 调用视频搜索端点并传入关键词
- **THEN** 系统 SHALL 返回匹配视频列表，支持分页

#### Scenario: 搜索用户
- **WHEN** 调用用户搜索端点并传入昵称
- **THEN** 系统 SHALL 返回匹配 UP 主列表（mid、昵称、粉丝数等）

### Requirement: B站下载地址与字幕
系统 SHALL 提供视频下载地址（单分P与全分P）与字幕内容采集。

#### Scenario: 获取下载地址
- **WHEN** 调用下载地址端点并传入 bvid
- **THEN** 系统 SHALL 返回各清晰度视频流与音频流地址

#### Scenario: 获取字幕
- **WHEN** 调用字幕端点并传入 bvid
- **THEN** 系统 SHALL 返回字幕语言列表与字幕行内容

### Requirement: B站热门与推荐
系统 SHALL 保留热门视频、相关推荐、热门系列采集能力。

#### Scenario: 获取热门视频
- **WHEN** 调用热门视频端点
- **THEN** 系统 SHALL 返回热门视频列表
