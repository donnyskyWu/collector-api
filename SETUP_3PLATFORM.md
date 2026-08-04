# 微信视频号采集 — 三端部署指南

## 架构

```
每台机器的部署是一样的：
  微信桌面客户端（扫码登录 + 保持运行）
    ↓ 代理自动注入 JS
  wx_channels_download（Go 二进制）
    ↓ HTTP API :2022
  你的采集脚本（调用 API）
```

---

## 一、安装微信客户端

### macOS
```bash
# 从 App Store 或官网 安装，然后扫码登录
# 确认视频号可用：左侧栏 → 视频号图标
```

### Windows
```bash
# 从官网 download 安装
# dll 方式或绿色版都行
# 登录后确认视频号可用
```

### Linux (Ubuntu/Debian/Fedora/CentOS 8+)
```bash
# 微信 Linux Universal 版（推荐）
# 下载页面: https://linux.weixin.qq.com/
# 或命令行：
# Ubuntu/Debian:
wget https://dldir1.qq.com/weixin/Windows/Linux/weixin.deb -O /tmp/wechat.deb
sudo dpkg -i /tmp/wechat.deb

# Fedora/CentOS 8+:
wget https://dldir1.qq.com/weixin/Windows/Linux/weixin.rpm -O /tmp/wechat.rpm
sudo rpm -ivh /tmp/wechat.rpm

# 启动、扫码登录
wechat
```

> CentOS 7 注意：GLIBC 版本可能不够（需要 2.28+）。
> 解决方案：升级到 CentOS 8 / Rocky Linux，或用容器运行。

---

## 二、安装 wx_channels_download

### 下载二进制

```bash
# 创建目录
mkdir -p ~/wx_gateway && cd ~/wx_gateway

# macOS arm64
wget https://github.com/ltaoo/wx_channels_download/releases/download/v260714/wx_video_download_v260714_darwin_arm64.zip
unzip wx_video_download_v260714_darwin_arm64.zip

# macOS x86_64
wget https://github.com/ltaoo/wx_channels_download/releases/download/v260714/wx_video_download_v260714_darwin_x86_64.zip
unzip wx_video_download_v260714_darwin_x86_64.zip

# Linux x86_64
wget https://github.com/ltaoo/wx_channels_download/releases/download/v260714/wx_video_download_v260714_linux_x86_64.tar.gz
tar xzf wx_video_download_v260714_linux_x86_64.tar.gz

# Linux arm64
wget https://github.com/ltaoo/wx_channels_download/releases/download/v260714/wx_video_download_v260714_linux_arm64.tar.gz
tar xzf wx_video_download_v260714_linux_arm64.tar.gz

# Windows
# 下载 zip，解压到目录
```

### 创建最小配置

```bash
cat > ~/wx_gateway/config.yaml << 'EOF'
api:
  protocol: "http"
  hostname: "127.0.0.1"
  port: 2022
proxy:
  system: true
  hostname: "127.0.0.1"
  port: 2023
  skipInstallRootCert: false
download:
  defaultHighest: false
  dir: "~/Downloads/wechat_videos"
EOF
```

### 启动

```bash
cd ~/wx_gateway

# macOS: 首次需要授权系统代理 + 安装根证书（弹窗确认）
sudo ./wx_video_download --config config.yaml

# Linux: 不需要 sudo
./wx_video_download --config config.yaml

# Windows: 以管理员身份运行
wx_video_download.exe --config config.yaml
```

**首次启动流程：**
1. 程序弹出 macOS 系统代理授权 → 点"允许"
2. 程序安装根证书到系统信任链 → 输入密码确认
3. 打开微信，点开视频号页面（随便刷一下）
4. 浏览器打开 `http://127.0.0.1:2022/channels`
5. 看到 WebSocket 连接状态变成绿色 ✅ → 一切就绪

---

## 三、安装采集脚本

```bash
# 放到任何你想运行的目录
cp wechat_channels_client.py /path/to/your/project/
pip install requests
```

### 验证连接

```bash
python3 wechat_channels_client.py status
# 应返回:
# {
#   "code": 0,
#   "data": {
#     "version": "260714",
#     "channels": { "available": true }
#   }
# }
```

---

## 四、三端通用操作

所有操作三端完全一致，没有任何平台差异。

### 1. 搜索作者

```bash
python3 wechat_channels_client.py search "张小娴"
# 返回: [{ username, nickname, signature }]
```

### 2. 获取作者全部视频 + 点赞数据

```bash
python3 wechat_channels_client.py videos xxxxx@finder
# 返回: {
#   contact: { username, nickname },
#   feeds_count: 187,
#   video_count: 187,
#   videos: [
#     {
#       object_id, object_nonce_id,
#       title, create_time,
#       download_url, cover_url,
#       duration, media_specs,
#       like_count, fav_count,
#       forward_count, comment_count
#     }
#   ]
# }
```

### 3. 下载视频

```bash
# 从上面 videos 拿到 object_id 和 object_nonce_id
python3 wechat_channels_client.py download <oid> <nid>
# 等待下载完成 → 文件在 ~/Downloads/wechat_videos/
```

### 4. 单条视频详情

```bash
python3 wechat_channels_client.py info <oid> <nid>
# 返回: 下载地址 + 点赞/收藏/转发/评论数
```

### 5. 通过分享链接解析（不需要视频号客户端连接）

```bash
python3 wechat_channels_client.py parse-sph https://weixin.qq.com/sph/Axv548mzBF
# 返回: 标题、作者、下载地址、互动数据
```

> `parse-sph` 不需要 WeChat 客户端和 WebSocket 连接，
> 但需要配置 `cloudflare.sphCookie`（从腾讯元宝抓包获取）。

---

## 五、远程调用（Linux 服务器无桌面场景）

如果你想在无桌面的 Linux 服务器上用，只需**一台有桌面的机器跑网关**，服务器远程调：

### 网关机器（有桌面的 Win/Mac/Linux）

```bash
# 开启远程 API（默认是 127.0.0.1:2022）
# 方案 A：SSH 隧道（安全，推荐）
ssh -L 2022:127.0.0.1:2022 your-server-ip

# 方案 B：改 config.yaml 监听 0.0.0.0
# api:
#   hostname: "0.0.0.0"
#   port: 2022
# 然后服务器上设环境变量：
export WX_CHANNELS_API="http://网关IP:2022"
```

### 无桌面 Linux 服务器

```bash
# 只需要 Python + requests，不需要 Go 二进制
export WX_CHANNELS_API="http://网关IP:2022"
python3 wechat_channels_client.py search "关键词"
python3 wechat_channels_client.py videos <username>
```

---

## 六、自动化（生产部署）

### systemd 服务（Linux）

```ini
# /etc/systemd/system/wx-gateway.service
[Unit]
Description=WeChat Channels Gateway
After=network.target

[Service]
Type=simple
User=你的用户名
WorkingDirectory=/home/你的用户名/wx_gateway
ExecStart=/home/你的用户名/wx_gateway/wx_video_download --config config.yaml
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable wx-gateway
sudo systemctl start wx-gateway
```

### 开机自启（macOS）

```bash
# 用 launchctl 或直接加到登录项
# "系统设置" → "通用" → "登录项" → 添加 wx_video_download
```

### Windows 服务

```bash
# 用 NSSM（Non-Sucking Service Manager）
nssm install WxGateway "C:\path\to\wx_video_download.exe"
nssm start WxGateway
```

---

## 七、常见问题

| 问题 | 原因 | 解决 |
|------|------|------|
| `请先初始化客户端 socket 连接` | WeChat 视频号页面未打开 | 打开微信 → 点视频号图标 |
| `安装证书失败` | macOS 权限不足 | 首次运行用 sudo |
| `channels.available: false` | 代理未连接 | 检查 `http://127.0.0.1:2022/channels` WebSocket |
| `search 返回空` | 微信没开视频号页面 | 先刷一下视频号 |
| Linux 找不到 wechat | 微信未安装 | `which wechat` 检查路径 |
| CentOS 7 GLIBC 错误 | 系统 libc 版本低 | 升级到 Rocky Linux 或 Ubuntu |
