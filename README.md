# unify-collector-api

> **多平台自媒体数据采集的统一 REST API** — 微信公众号 / 视频号 / 抖音 / 抖音直播 / B 站 / 快手 / 小红书
>
> 一份 README 覆盖 **从 0 到上线**: 跨平台安装 → 启动 → 调试 → 完整 130 个 API 端点 → SDK 调用 → 部署 → 故障排查

---

## 能力总览 (速查)

> 更新：2026-06-21。详细使用说明见 `采集能力总览与使用手册.md`。

| 能力 | 抖音 | 视频号 | 公众号 | 快手 | 小红书 | B站 |
|------|:----:|:------:|:------:|:----:|:------:|:---:|
| 账号信息/昵称 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 粉丝总数 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 粉丝明细列表 | ✅ | ❌ | ✅ 首批 | ❌ | ❌ | — |
| 粉丝画像 | — | ✅ | ✅ 分组 | ✅ | — | — |
| 作品/文章列表 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 作品/文章互动数据 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 作品下载(无水印) | ✅ | ✅ | ✅ 正文 | ✅ | ✅ | ✅ |

> ✅ 可用　❌ 平台限制不可用　— 无此维度

**关键限制与注意点**（避免误判为 Bug）：
- **粉丝明细列表**：视频号/快手/小红书 Web/后台均无逐个粉丝 API，只能拿总数+画像；公众号仅内联首批约 20 条。
- **快手内部接口**：Cookie 必须为创作者后台 (cp.kuaishou.com) 登录态（含 `kuaishou.web.cp.api_st`），主站登录态会 `result=109` 全 0。
- **快手作品下载地址**：用外部 `user-videos`（传 userEid）批量拿无水印 mp4；创作者后台列表与桌面 `parse-video` 拿不到。
- **公众号互动数据/粉丝**：仅对自己账号有效（`/article-data`、`/articles-with-data`、`/follower-stats`）。
- **首次浏览器类接口较慢**：快手/小红书/公众号扫码会启动无头 Chromium，首次约 15~30s，后续复用更快。

---

## 目录

1. [5 分钟快速开始](#1-5-分钟快速开始)
2. [跨平台安装](#2-跨平台安装)
3. [环境变量与配置](#3-环境变量与配置)
4. [启动与调试](#4-启动与调试)
5. [响应格式与错误码](#5-响应格式与错误码)
6. [认证与限流](#6-认证与限流)
7. [完整 API 端点目录](#7-完整-api-端点目录)
8. [SDK 调用示例](#8-sdk-调用示例)
9. [本地扫码登录 helper](#9-本地扫码登录-helper)
10. [架构概览](#10-架构概览)
11. [生产部署](#11-生产部署)
12. [故障排查 FAQ](#12-故障排查-faq)
13. [附录](#13-附录)

---

## 1. 5 分钟快速开始

### 1.1 选择你的平台

| 平台 | 一行命令 (假设已 `git clone` + `cd`) |
|------|---------|
| **macOS** | `brew install python@3.11 && python3.11 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && playwright install chromium && cp .env.example .env 2>/dev/null || true && export API_TOKEN=$(openssl rand -hex 32) && export CREDENTIAL_FERNET_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())") && python -m uvicorn app.main:app --reload` |
| **Linux (Ubuntu/Debian)** | 见 [§2.2 Linux 安装](#22-linuxubuntu--debian) |
| **Windows (PowerShell)** | 见 [§2.3 Windows 安装](#23-windows) |

启动后访问 `http://127.0.0.1:8000/docs` 看到 Swagger UI 即成功。

### 1.2 第一个调用 (curl)

```bash
# 健康检查
curl http://127.0.0.1:8000/livez
# → {"code":0,"message":"success","data":{"alive":true},...}

# 列出账号 (需 token)
curl -H "Authorization: Bearer $API_TOKEN" http://127.0.0.1:8000/api/v1/accounts
```

---

## 2. 跨平台安装

### 2.1 macOS (Apple Silicon / Intel)

**前置**: Python 3.11+, Git, Homebrew

```bash
# 1. 安装 Python (如未装)
brew install python@3.11

# 2. 克隆并进入项目
git clone <repo-url> unify-collector-api
cd unify-collector-api

# 3. 创建虚拟环境 + 安装依赖
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 4. 装 Playwright Chromium (首次必装)
playwright install chromium
# macOS 可能需要系统权限,首次启动浏览器会弹窗

# 5. 生成密钥
export API_TOKEN=$(openssl rand -hex 32)
export CREDENTIAL_FERNET_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")

# 6. 启动
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**macOS 特殊注意**:
- `CHROME_EXECUTABLE_PATH` 留空,自动用 Mac 系统 Chrome (`/Applications/Google Chrome.app`)
- 如果你装的是 Chrome Beta/Dev/Canary,设置 `CHROME_EXECUTABLE_PATH=/Applications/Google Chrome Beta.app/Contents/MacOS/Google Chrome Beta`
- 终端首次执行 Playwright 会请求"辅助功能权限"才能驱动浏览器

### 2.2 Linux (Ubuntu / Debian)

**前置**: Python 3.11+, Git, Chromium 系统库

```bash
# 1. 系统依赖 (Playwright Chromium 需要)
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
    python3.11 python3.11-venv python3.11-dev \
    fonts-noto-cjk fonts-noto-color-emoji \
    libnss3 libatk-bridge2.0-0 libxkbcommon0 libxcomposite1 \
    libxdamage1 libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2 \
    tzdata curl

# 2. 克隆 + 虚拟环境
git clone <repo-url> unify-collector-api
cd unify-collector-api
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 3. Playwright 浏览器
playwright install chromium
# 若需 root 跑(容器内),加 --with-deps
# playwright install --with-deps chromium

# 4. 密钥 + 启动
export API_TOKEN=$(openssl rand -hex 32)
export CREDENTIAL_FERNET_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**Linux 特殊注意**:
- `CHROME_EXECUTABLE_PATH` **不需**设,Docker 镜像已含 `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`
- 中文截图为 `□` → 装 `fonts-noto-cjk` (上面已加)
- Docker 内用 `mcr.microsoft.com/playwright/python:v1.49.0-jammy` 基础镜像,无需手动装 Chromium

### 2.3 Windows

**前置**: Python 3.11+, Git, 推荐 PowerShell 7+

```powershell
# 1. 安装 Python (winget 或官网)
winget install Python.Python.3.11

# 2. 克隆
git clone <repo-url> unify-collector-api
cd unify-collector-api

# 3. 虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# 若提示"无法加载脚本",先跑:
# Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned

# 4. 依赖
python -m pip install --upgrade pip
pip install -r requirements.txt

# 5. Playwright 浏览器
playwright install chromium

# 6. 密钥
$API_TOKEN = -join ((1..32) | ForEach-Object { '{0:x}' -f (Get-Random -Max 16) })
$CREDENTIAL_FERNET_KEY = python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# 7. 启动
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Windows 特殊注意**:
- `CHROME_EXECUTABLE_PATH` 留空,自动用 `channel="chrome"` 找系统 Chrome
- 路径用 `\` 反斜杠,代码已处理跨平台
- Windows Defender 可能首次慢 — 把 `.venv` 和 `data/` 加白名单
- 中文用户名 / 空格路径可能导致 Playwright 启动失败,推荐放 `C:\projects\`

### 2.4 验证安装成功

任意平台,启动后:

```bash
curl http://127.0.0.1:8000/livez
```

期望输出:
```json
{
  "code": 0,
  "message": "success",
  "data": {"alive": true},
  "request_id": "req_xxxxxxxxxxxx",
  "timestamp": 1781592000000
}
```

**Swagger UI**: `http://127.0.0.1:8000/docs`
**ReDoc**: `http://127.0.0.1:8000/redoc`
**OpenAPI JSON**: `http://127.0.0.1:8000/openapi.json`

---

## 3. 环境变量与配置

所有配置通过 `.env` 文件 (启动目录) 或环境变量传入。**生产必填**两项缺一不可。

### 3.1 必填 (生产)

| 变量 | 用途 | 生成方式 |
|------|------|---------|
| `API_TOKEN` | 客户端 Bearer token (32+ 字符) | `openssl rand -hex 32` |
| `CREDENTIAL_FERNET_KEY` | 凭据加密密钥 (44 字节 base64) | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |

**如果缺失**:
- `API_TOKEN` 缺失且值是 `change-me-in-production` → 启动后所有非公开端点返 **401 "API_TOKEN 未配置"**
- `CREDENTIAL_FERNET_KEY` 缺失 → **启动即崩** `RuntimeError: CREDENTIAL_FERNET_KEY 未配置`

### 3.2 可选 (有合理默认值)

| 变量 | 默认 | 说明 |
|------|------|------|
| `ALLOW_PLAINTEXT_CREDENTIALS` | `false` | 仅 dev/test 允许凭据明文存储,生产必须 false |
| `HOST` | `0.0.0.0` | 监听地址 |
| `PORT` | `8000` | 监听端口 |
| `LOG_LEVEL` | `INFO` | DEBUG / INFO / WARNING / ERROR |
| `DATA_DIR` | `./data` | 持久化目录 (账号 DB / cookie 文件 / 日志) |
| `ALERT_WEBHOOK_URL` | (空) | 账号状态 webhook 接收方,空=不推送 |
| `WEBHOOK_SECRET` | (空) | HMAC-SHA256 签名密钥,设了后 webhook body 带 `X-Webhook-Signature: sha256=...` |
| `TRUSTED_PROXIES` | (空) | 逗号分隔的代理 IP,如 `10.0.0.1,127.0.0.1`,设了才信任 X-Forwarded-For |
| `ALLOWED_HOSTS` | (空) | 逗号分隔的允许 Host 头,如 `api.example.com`,设了启用 TrustedHostMiddleware |
| `OUTPUT_ROOT` | `~/Documents` | 公众号下载保存目录 |
| `KUAI_SHOU_COOKIE_FILE` | `data/kuaishou_cookies.json` | 快手 cookie 持久化路径 |
| `WX_SDK_PATH` | `./libs/wx_video_sdk` | 视频号 SDK 路径 |
| `CORS_ALLOWED_ORIGINS` | (空) | 逗号分隔跨域白名单,空=拒绝所有跨域 (生产安全默认) |

### 3.3 限流 / 巡检 / 加密 (一般不改)

| 变量 | 默认 | 说明 |
|------|------|------|
| `RATE_LIMIT_PER_ACCOUNT` | 10 | 单账号每分钟最大请求数 (客户端侧) |
| `RATE_LIMIT_GLOBAL` | 50 | 全局每秒最大请求数 (客户端侧) |
| `API_RATE_LIMIT_PER_MIN` | 120 | 单 token 每分钟最大请求数 (服务端) |
| `API_RATE_LIMIT_PER_IP_PER_MIN` | 200 | 单 IP 每分钟最大请求数 (服务端) |
| `QR_POLL_RATE_LIMIT_PER_MIN` | 30 | 单 session 每分钟最大 poll 次数 |
| `QR_MAX_SESSIONS` | 50 | 同时存在的 QR 会话上限 (满了排队 30s) |
| `QR_MAX_CONCURRENT_START` | 5 | 同时启动 QR 的并发数 |
| `QR_CLEANUP_INTERVAL` | 30 | QR 过期 session 清理任务间隔 (秒) |
| `QR_SESSION_TTL_SECONDS` | 300 | QR session 默认过期时间 (秒) |
| `CIRCUIT_BREAKER_THRESHOLD` | 5 | 单账号连续失败 N 次触发熔断 |
| `CIRCUIT_BREAKER_TIMEOUT` | 300 | 熔断持续秒数 |
| `ACCOUNT_BATCH_IMPORT_MAX` | 50 | 批量导入最大条数 |

### 3.4 示例 .env

```bash
# .env (项目根目录, 不入库)

# === 必填 ===
API_TOKEN=test-key-replace-me-32-chars-minimum
CREDENTIAL_FERNET_KEY=mkULwzyx-A6JPHXxwprTlpvNo_wuL_sC_0JMz77BhQs=

# === 可选 ===
DATA_DIR=./data
LOG_LEVEL=INFO
ALLOWED_HOSTS=api.example.com,localhost
TRUSTED_PROXIES=10.0.0.1,127.0.0.1
WEBHOOK_SECRET=replace-me-with-random-32-bytes
ALERT_WEBHOOK_URL=https://your-webhook-receiver.example.com/notify
```

---

## 4. 启动与调试

### 4.1 启动方式

```bash
# 方式 A: 纯开发 (热重载)
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 方式 B: 模拟生产 (单进程, 关 reload)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1

# 方式 C: 反向代理后
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers

# 方式 D: Docker (推荐生产)
docker run -d --name collector -p 8000:8000 \
  -e API_TOKEN=$API_TOKEN \
  -e CREDENTIAL_FERNET_KEY=$CREDENTIAL_FERNET_KEY \
  -e ALLOWED_HOSTS=api.example.com \
  -v $(pwd)/data:/data \
  unify-collector-api:latest
```

### 4.2 调试模式

```bash
# 详细日志
LOG_LEVEL=DEBUG python -m uvicorn app.main:app --reload

# 单独看 QR / Webhook / Patrol 日志
grep "collector.qr" api.log
grep "collector.webhook" api.log
grep "collector.patrol" api.log

# 实时看 SQL (开 PRAGMA, 需要改 store.py 临时加 echo=True)
```

### 4.3 关键诊断端点

| 端点 | 用途 | 需鉴权 |
|------|------|--------|
| `GET /livez` | 进程存活 (K8s liveness) | ❌ |
| `GET /readyz` | 服务就绪 (K8s readiness),含 DB 检查 | ❌ |
| `GET /api/health` | 组件级健康 (QR 管理器 / Patrol 状态) | ❌ |
| `GET /api/stats` | API 路由数 + 运行时信息 | ❌ |
| `GET /metrics` | Prometheus 指标 (14 个核心指标) | ❌ |
| `GET /api/v1/accounts/health` | 账号健康仪表盘 (每个账号 last_alive) | ✅ |
| `GET /api/v1/accounts/relogin` | 待重新登录的账号列表 | ✅ |

### 4.4 调试一个具体账号

```bash
# 1. 看账号状态
curl -H "Authorization: Bearer $API_TOKEN" \
  "http://127.0.0.1:8000/api/v1/accounts?platform=kuaishou" | jq

# 2. 看账号健康 (小时数)
curl -H "Authorization: Bearer $API_TOKEN" \
  http://127.0.0.1:8000/api/v1/accounts/health | jq

# 3. 重置熔断 (被风控后) — 抖音/视频号/kuaishou 都支持
curl -X POST -H "Authorization: Bearer $API_TOKEN" \
  http://127.0.0.1:8000/api/v1/internal/douyin/accounts/acc_xxx/reset-circuit-break

# 4. 手动刷新 cookie — 仅 抖音/视频号
curl -X POST -H "Authorization: Bearer $API_TOKEN" \
  http://127.0.0.1:8000/api/v1/internal/douyin/accounts/acc_xxx/refresh

# 5. kuaishou 目前无 reset-circuit-break / refresh 端点,需手动改 DB
# 或先 delete 再 import
curl -X DELETE -H "Authorization: Bearer $API_TOKEN" \
  http://127.0.0.1:8000/api/v1/accounts/acc_xxx
# 然后用 /api/v1/accounts/import-cookie 重新导入
```

---

## 5. 响应格式与错误码

### 5.1 统一响应 Envelope

**所有非 422 响应** 都用这个 envelope:

```json
{
  "code": 0,                  // 业务状态码 (0 = 成功)
  "message": "success",        // 人类可读消息
  "data": { /* 业务数据 */ },   // null 表示无数据
  "request_id": "req_xxxx",    // 12-hex 请求 ID (用于日志关联)
  "timestamp": 1781592000000   // 毫秒时间戳
}
```

**FastAPI 422 校验错误** (参数错误) 仍走 FastAPI 默认 schema:
```json
{
  "detail": [
    {"type": "missing", "loc": ["query", "account_id"], "msg": "Field required"}
  ]
}
```

### 5.2 业务错误码

错误码与 HTTP 状态码映射 (源: `app/core/exceptions.py`):

| code | 含义 | HTTP | 触发场景 |
|------|------|------|---------|
| `0` | 成功 | 200/201 | - |
| `40001` | 参数错误 | 400 | 缺必填字段、字段格式不对、SSRF 拦截 |
| `40002` | 认证失败 | 401 | 缺 token / token 错 / `API_TOKEN` 未配置 |
| `40003` | 权限不足 | 403 | 账号被禁用 / 跨租户访问 |
| `40004` | 资源不存在 | 404 | account_id 不存在 / note_id 不存在 |
| `40005` | 频率超限 | 429 | per-token 或 per-IP 触发限流,响应头有 `Retry-After` |
| `40006` | 服务器内部错误 | 500 | 未捕获异常,真·我方故障 |
| `40007` | 上游采集失败 | 502 | 平台 anti-bot / cookie 过期 / 网络失败 / 熔断 |
| `40007` | 留桩未实现 | 501 | `wechat-service` / `wecom` 等接口返 501 时 code 仍是 40007 |
| `40008` | 请求超时 | 504 | 上游平台响应超时 |
| (无) | FastAPI 422 | 422 | Pydantic 入参校验失败 (body 不走业务 envelope) |

### 5.3 HTTP 状态码语义

| HTTP | 含义 |
|------|------|
| 200 | 成功 (包括业务 code != 0,但响应结构仍返回 envelope) |
| 401 | 鉴权失败,客户端应检查 token |
| 422 | 参数 schema 校验失败,客户端应检查请求体 |
| 429 | 限流,客户端应按 `Retry-After` 退避 |
| 500/502 | 服务端错误,客户端应稍后重试并带上 `request_id` 给服务端定位 |

### 5.4 限流响应头

触发限流时,响应会带:
```
HTTP/1.1 429 Too Many Requests
Retry-After: 60
X-RateLimit-Limit: 120
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1781592060
```

---

## 6. 认证与限流

### 6.1 认证

除下面 11 个白名单路径/前缀外,所有端点需 `Authorization: Bearer {API_TOKEN}`:

| 路径 | 用途 |
|------|------|
| `GET /` | 服务信息 |
| `GET /livez`, `/readyz`, `/metrics` | K8s 探针 |
| `GET /api/health`, `/api/stats`, `/api/auth/keys` | 监控 |
| `GET /docs`, `/openapi.json`, `/redoc` | API 文档 |
| `/api/accounts/*` (前缀) | 旧版账号健康 (前缀保留,端点已被 §7.2 替代) |
| `/api/v1/internal/douyin/health` | 抖音健康 (K8s 探针) |

**示例**:
```bash
curl -H "Authorization: Bearer $API_TOKEN" http://127.0.0.1:8000/api/v1/accounts
```

### 6.2 限流

- **per-token**: 120 req/min (默认)
- **per-IP**: 200 req/min (默认)
- **per-session QR poll**: 30 req/min

超限返 429 + `Retry-After: 60`,所有限流错误都带 `request_id` 便于排查。

### 6.3 反代配置 (生产)

如果前面挂了 nginx/ALB,需要:

1. **信任代理 IP** (否则 per-IP 限流算到反代上):
   ```bash
   TRUSTED_PROXIES=10.0.0.1,127.0.0.1
   ```
2. **启动加 `--proxy-headers`** (让 uvicorn 读 `X-Forwarded-For`):
   ```bash
   uvicorn app.main:app --proxy-headers
   ```
3. **白名单 Host** (防 Host header 攻击):
   ```bash
   ALLOWED_HOSTS=api.example.com
   ```

---

## 7. 完整 API 端点目录

> **总计 130 个端点** (按 tag 分组)。所有路径前缀 `http://{host}:{port}`,非白名单端点需 `Authorization: Bearer {API_TOKEN}`。
>
> 想看完整 OpenAPI schema: `GET /openapi.json`

### 7.1 基础设施 (7)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 服务基本信息 |
| GET | `/livez` | K8s liveness probe |
| GET | `/readyz` | K8s readiness probe (含 DB 检查) |
| GET | `/api/health` | 组件级健康 (QR / Patrol / Webhook) |
| GET | `/api/stats` | API 路由数 + 运行时信息 |
| GET | `/api/auth/keys` | 认证信息 (兼容老端点) |
| GET | `/metrics` | Prometheus 指标 (14 个核心指标) |

### 7.2 统一账号管理 (8)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/accounts` | 列出账号 (支持 `platform`/`status`/`keyword` 筛选,`page`/`page_size` 分页) |
| POST | `/api/v1/accounts/import` | 导入账号 (完整 credential JSON) |
| POST | `/api/v1/accounts/batch-import` | 批量导入 (最多 50 条/请求) |
| POST | `/api/v1/accounts/import-cookie` | **快速导入**: 只传 cookie 字符串 (仅 douyin / kuaishou) |
| GET | `/api/v1/accounts/{account_id}` | 账号详情 |
| DELETE | `/api/v1/accounts/{account_id}` | 删除账号 |
| GET | `/api/v1/accounts/health` | 账号健康仪表盘 (last_alive / hours_since_alive) |
| GET | `/api/v1/accounts/relogin` | 待重登的账号列表 |

### 7.3 统一扫码登录 (3)

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/auth/qrcode` | 启动扫码 (返回 base64 QR 图 + session_id) |
| GET | `/api/v1/auth/poll?session_id=xxx` | 轮询扫码状态 (pending/scanned/confirmed/expired) |
| DELETE | `/api/v1/auth/qrcode?session_id=xxx` | 取消扫码 |

### 7.4 微信公众号 (17)

前缀: `/api/v1/internal/wechat-mp/`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/login/cookie` | Cookie + Token 登录 (返回 active/inactive) |
| POST | `/login/qrcode` | 扫码登录 (Playwright 启动浏览器) |
| GET | `/login/status` | 检查登录状态 |
| GET | `/search-account` | 搜索公众号 (返回 fakeid) |
| GET | `/article-list` | 公众号已发布文章列表 |
| GET | `/publish-list` | 自己账号的发表记录 (含 appmsgid/itemidx) |
| GET | `/article-download` | 下载单篇文章正文 (含图片, base64 资源) |
| POST | `/article-collect` | 批量采集历史文章 (任务追踪) |
| GET | `/article-data` | **自己文章互动数据** (阅读/在看/点赞/评论/分享, 图文分析页) |
| GET | `/articles-with-data` | **一键拉取全部文章+互动数据** (限速批量) |
| GET | `/article-stats` | 文章互动数据 (web 通道受限, 仅正文; 推荐用 `/article-data`) |
| GET | `/articles` | 已采集文章列表 (SQLite 分页) |
| GET | `/articles/{article_id}` | 已采集文章详情 |
| GET | `/accounts` | 已采集公众号列表 |
| GET | `/tasks/{task_id}` | 采集任务状态 |
| GET | `/follower-stats` | 自己账号粉丝总数/分组 (用户管理页解析) |
| GET | `/follower-list` | 自己账号粉丝列表 (openid/昵称/关注时间, 首批内联) |

> **互动数据说明**: `/article-data` 与 `/articles-with-data` 通过后台「图文分析」页 (`/misc/appmsganalysis`) 解析, 仅需 PC 网页登录态即可拿到自己文章的阅读/在看/点赞/评论/分享等真实数据, 无需手机端抓包。仅对**自己的账号**有效。

**调用流程**:
1. `POST /login/cookie` 或 `POST /login/qrcode` 拿到 cookie+token
2. 内部调用 `search-account` → 拿到 `fakeid`
3. 用 `fakeid` 调 `article-list` / `article-download`

### 7.5 视频号 (28)

前缀: `/api/v1/internal/wechat-channels/`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/auth/qrcode` | 生成登录二维码 |
| POST | `/auth/status` | 轮询扫码状态 |
| POST | `/auth/cookie` | Cookie 直接登录 |
| GET | `/auth/sessions` | 列出所有登录会话 |
| DELETE | `/auth/sessions/{account_id}` | 登出指定账号 |
| GET | `/accounts` | 账号列表 |
| GET | `/accounts/{account_id}` | 账号详情 |
| PATCH | `/accounts/{account_id}` | 更新账号配置 (昵称/代理) |
| DELETE | `/accounts/{account_id}` | 删除账号 |
| POST | `/accounts/{account_id}/refresh` | 刷新登录态 |
| POST | `/accounts/{account_id}/reset-circuit-break` | 重置熔断 |
| GET | `/accounts/{account_id}/profile` | **账号资料** (昵称/头像/粉丝总数/作品数, 来自 auth_data) |
| GET | `/accounts/{account_id}/stats` | 账号统计汇总 |
| GET | `/accounts/{account_id}/videos` | 账号视频列表 (含下载地址/完播率) |
| GET | `/accounts/{account_id}/videos/stats` | 视频统计汇总 |
| GET | `/videos/{export_id}` | 单视频详情 (export_id 含斜杠, 路径匹配) |
| GET | `/video-list` | 视频列表 (规范路径, 含 video_url 下载地址) |
| GET | `/video-stats` | 视频详细数据 |
| GET | `/follower-stats` | 粉丝统计 (总数来自 fansCount, 稳定可靠) |
| GET | `/follower-portrait` | **粉丝画像** (年龄/性别/地域分布聚合) |
| GET | `/follower-list` | 粉丝明细列表 (视频号无此接口, 受限) |
| GET | `/live-list` | 直播列表 |
| GET | `/live-stats` | 单场直播详情 |
| GET | `/accounts/{account_id}/lives` | 直播回放列表 |
| GET | `/accounts/{account_id}/lives/daily-summary` | 直播日汇总 |
| GET | `/accounts/{account_id}/lives/fans-trend` | 直播粉丝趋势 |
| GET | `/accounts/{account_id}/lives/history` | 直播历史 |
| GET | `/accounts/{account_id}/live` | 兼容旧接口 |

### 7.6 视频号直播 (2)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/internal/wechat-channels-live/live-list` | 直播列表 |
| GET | `/api/v1/internal/wechat-channels-live/live-stats` | 直播详情 |

### 7.7 抖音 (17)

前缀: `/api/v1/internal/douyin/`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康 |
| GET | `/accounts` | 账号列表 |
| GET | `/accounts/{account_id}` | 账号详情 |
| DELETE | `/accounts/{account_id}` | 删除账号 |
| GET | `/accounts/{account_id}/profile` | 用户资料 (含头像/粉丝数) |
| GET | `/accounts/{account_id}/followers` | 粉丝列表 (legacy) |
| GET | `/accounts/{account_id}/following` | 关注列表 |
| GET | `/accounts/{account_id}/videos` | 作品列表 (legacy) |
| GET | `/accounts/{account_id}/videos/stats` | 作品统计 |
| POST | `/accounts/{account_id}/refresh` | 刷新登录态 |
| POST | `/accounts/{account_id}/reset-circuit-break` | 重置熔断 |
| POST | `/auth/cookie` | Cookie 登录 (传 `cookie` 字段) |
| GET | `/auth/sessions` | 列出所有登录会话 |
| GET | `/follower-stats` | 粉丝统计 |
| GET | `/follower-list` | 粉丝列表 |
| GET | `/video-list` | 作品列表 (规范路径) |
| GET | `/video-stats` | 作品详细数据 |

### 7.8 抖音直播 (2)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/internal/douyin-live/live-list` | 直播列表 |
| GET | `/api/v1/internal/douyin-live/live-stats` | 直播统计 |

### 7.9 抖音外部 (2)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/external/douyin/parse-video` | 解析抖音视频分享链接 (无需登录) |
| GET | `/api/v1/external/douyin/video-download` | 视频无水印下载 (需 video_url 或 photo_id) |

### 7.10 B 站 (15)

前缀: `/api/v1/internal/bilibili/`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/login/qrcode` | 生成登录二维码 (B 站官方 API,无需浏览器) |
| GET | `/login/poll` | 轮询扫码状态 |
| GET | `/popular` | 热门视频列表 |
| GET | `/popular/series` | 热门系列 (周榜) |
| GET | `/search` | 搜索视频 (按关键词) |
| GET | `/search/user` | 搜索用户 (按昵称找 UP 主) |
| GET | `/user/me` | 当前登录用户信息 |
| GET | `/user/me/videos` | 自己发布的作品 (需登录) |
| GET | `/user/{mid}/info` | 指定用户公开信息 |
| GET | `/user/{mid}/videos` | 用户投稿列表 |
| GET | `/video/{bvid}` | 视频详情 (三连/分P/字幕) |
| GET | `/video/{bvid}/playurl` | 单集下载地址 |
| GET | `/video/{bvid}/playurls` | 全部分P下载地址 |
| GET | `/video/{bvid}/related` | 相关视频推荐 |
| GET | `/video/{bvid}/subtitles` | 字幕内容 |

**B 站特殊**: 全程走 B 站官方 API,无需 Playwright。Cookie 持久化后无需重复登录。

### 7.11 快手内部 (4)

前缀: `/api/v1/internal/kuaishou/`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/follower-stats` | 粉丝统计：粉丝数/获赞/关注/昵称 (需 account_id) |
| GET | `/follower-list` | 粉丝画像 (性别/年龄/地域/活跃时段)，**无逐个粉丝明细** |
| GET | `/video-list` | 创作者后台作品列表 (播放/点赞/评论/封面，**不含下载地址**) |
| GET | `/video-stats` | 作品详细数据 (需 video_url 或 photo_id) |

> **内部接口前置条件**：账号 Cookie 必须是**创作者后台**(cp.kuaishou.com) 登录态
> (含 `kuaishou.web.cp.api_st`)，主站 (kuaishou.com) 登录态会返回 `result=109` 未授权。
> 首次调用会启动单例无头浏览器并把账号 Cookie 注入上下文，约 30s 后返回 (后续复用更快)。
>
> **粉丝列表说明**：快手创作者后台不提供逐个粉丝列表，仅返回聚合画像；与视频号/小红书 web 端限制一致。

### 7.12 快手外部 (4)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/external/kuaishou/parse-video` | 解析快手视频分享链接 |
| GET | `/api/v1/external/kuaishou/video-download` | 视频无水印下载 (需分享链接) |
| GET | `/api/v1/external/kuaishou/search-video` | 搜索快手视频 |
| GET | `/api/v1/external/kuaishou/user-videos` | 用户作品列表 (传 userEid，**每条含无水印 mp4 下载地址**) |

> **自己作品的下载地址**：创作者后台列表不含视频地址；用 `user-videos` 传自己的 `userEid`
> (形如 `3xf45pv79h23zak`)，可批量拿到每条作品的无水印 `video_url`(带 pkey 签名，约 1h 有效)。
> 桌面 `/short-video/{photoId}` 页面的 `parse-video` 多数情况拿不到 `video_url`(快手桌面页懒加载视频流)。

### 7.13 小红书 (16)

前缀: `/api/v1/internal/xiaohongshu/`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/auth/login` | 扫码登录 (返回 base64, 二维码 5 分钟有效) |
| GET | `/auth/status` | 查询登录状态 |
| POST | `/auth/cookie` | 导入 Cookie (字段名 `cookie_str`) |
| GET | `/user/me` | **自己账号资料** (user_id/粉丝数/关注数) |
| GET | `/user/{user_id}` | 用户资料 (含粉丝数/关注数) |
| GET | `/user/{user_id}/notes` | 用户笔记列表 (含点赞数/xsec_token, 可直接下载) |
| POST | `/search/note` | 搜索笔记 (body: `keyword`, `page`, `page_size`) |
| POST | `/search/user` | 搜索用户 |
| GET | `/note/{note_id}` | 笔记详情 |
| GET | `/note/{note_id}/comments` | 笔记评论 |
| POST | `/download` | 下载笔记 (无水印) |
| POST | `/interact/like` | 点赞笔记 |
| POST | `/interact/comment` | 评论笔记 |
| POST | `/interact/favorite` | 收藏笔记 |
| POST | `/publish/image` | 发布图文 |
| POST | `/publish/video` | 发布视频 |

**小红书特殊**: 搜索/笔记需 Playwright 启动 Chromium,首次调用慢 (15-25s),之后复用单例快。

**粉丝列表说明**: 小红书 Web 端不提供"粉丝明细列表"API (实测 `/fans` 系列接口均不可用),仅能拿到粉丝总数 (见 `/user/me`)。作品互动数据中,作品列表内联点赞数;完整数据 (点赞/收藏/评论) 用 `/note/{id}` 获取。

### 7.14 服务号 (4, 留桩)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/internal/wechat-service/article-list` | [未实现] 返 501 |
| GET | `/api/v1/internal/wechat-service/article-stats` | [未实现] |
| GET | `/api/v1/internal/wechat-service/follower-list` | [未实现] |
| GET | `/api/v1/internal/wechat-service/follower-stats` | [未实现] |

### 7.15 企业微信 (1, 留桩)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/internal/wecom/customer-list` | [未实现] |

### 7.16 视频号外部 (2, 留桩)

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/external/wechat-channels/follower-stats` | [未实现] |
| GET | `/api/v1/external/wechat-channels/search-video` | [未实现] |

---

## 8. SDK 调用示例

### 8.1 Python (httpx)

完整 Python SDK 客户端:

```python
import httpx
import time
from typing import Optional

class CollectorClient:
    """unify-collector-api 官方 Python 客户端示例

    用法:
        client = CollectorClient("http://127.0.0.1:8000", "your-token")
        accounts = client.list_accounts(platform="kuaishou")
    """

    def __init__(self, base_url: str, token: str, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self._cli = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            trust_env=False,  # 避免 ALL_PROXY 干扰
        )

    def _request(self, method, path, **kwargs):
        """统一请求, 自动处理 envelope"""
        r = self._cli.request(method, path, **kwargs)
        # 422 / 401 / 200 全部用 raise_for_status 让 SDK 端处理
        if r.status_code >= 400 and r.status_code != 200:
            # 我们 envelope 的 4xx 通常仍是 200,这里处理 FastAPI 默认 422
            r.raise_for_status()
        body = r.json()
        # 我们 envelope: code != 0 视为业务错误
        if isinstance(body, dict) and "code" in body and body["code"] != 0:
            raise CollectorError(
                code=body.get("code"),
                message=body.get("message"),
                request_id=body.get("request_id"),
            )
        return body

    # ── 基础设施 ──
    def health(self):
        return self._request("GET", "/api/health")

    # ── 账号管理 ──
    def list_accounts(self, platform=None, status=None, keyword=None,
                       page=1, page_size=20):
        params = {"page": page, "page_size": page_size}
        if platform: params["platform"] = platform
        if status: params["status"] = status
        if keyword: params["keyword"] = keyword
        return self._request("GET", "/api/v1/accounts", params=params)["data"]

    def import_account(self, platform, credential, identity=None, nickname=""):
        return self._request("POST", "/api/v1/accounts/import", json={
            "platform": platform,
            "credential": credential,
            "identity": identity or {},
            "nickname": nickname or platform,
        })["data"]

    def import_cookie(self, platform, cookie, nickname=""):
        """快速导入: 浏览器 F12 复制的 cookie 字符串直接入库

        适用: douyin / kuaishou
        """
        return self._request("POST", "/api/v1/accounts/import-cookie", json={
            "platform": platform,
            "cookie": cookie,
            "nickname": nickname or platform,
        })["data"]

    def get_account(self, account_id):
        return self._request("GET", f"/api/v1/accounts/{account_id}")["data"]

    def delete_account(self, account_id):
        return self._request("DELETE", f"/api/v1/accounts/{account_id}")["data"]

    # ── 扫码登录 ──
    def start_qr_login(self, platform, wait_seconds=180):
        """启动扫码, 返回 (session_id, base64 QR 图)
        用法:
            sid, qr = client.start_qr_login("wechat_mp")
            print(f"请扫码, 2 分钟内有效")
            # 显示 QR 图 (前端 base64 → <img>)
            # 后台轮询:
            result = client.wait_qr_login(sid)
        """
        d = self._request("POST", "/api/v1/auth/qrcode",
                          json={"platform": platform})["data"]
        return d["session_id"], d.get("qrcode_base64", "")

    def poll_qr_login(self, session_id):
        return self._request("GET", "/api/v1/auth/poll",
                             params={"session_id": session_id})["data"]

    def wait_qr_login(self, session_id, timeout=180, interval=2):
        """阻塞等扫码完成"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.poll_qr_login(session_id)
            status = d.get("status")
            if status in ("confirmed", "expired", "error"):
                return d
            time.sleep(interval)
        return {"status": "timeout"}

    def cancel_qr_login(self, session_id):
        return self._request("DELETE", "/api/v1/auth/qrcode",
                             params={"session_id": session_id})["data"]

    # ── 平台数据 ──
    def kuaishou_follower_stats(self, account_id):
        return self._request("GET", "/api/v1/internal/kuaishou/follower-stats",
                             params={"account_id": account_id})["data"]

    def kuaishou_video_list(self, account_id, page=1, page_size=20):
        return self._request("GET", "/api/v1/internal/kuaishou/video-list",
                             params={"account_id": account_id, "page": page, "page_size": page_size})["data"]

    def xiaohongshu_search_note(self, keyword, page=1, page_size=20):
        return self._request("POST", "/api/v1/internal/xiaohongshu/search/note",
                             json={"keyword": keyword, "page": page, "page_size": page_size})["data"]

    def bilibili_popular(self, page=1, page_size=20):
        return self._request("GET", "/api/v1/internal/bilibili/popular",
                             params={"page": page, "page_size": page_size})["data"]

    def douyin_video_list(self, account_id, page=1, page_size=20):
        return self._request("GET", "/api/v1/internal/douyin/video-list",
                             params={"account_id": account_id, "page": page, "page_size": page_size})["data"]

    def wechat_mp_search_account(self, keyword, count=5, account_id=""):
        params = {"keyword": keyword, "count": count}
        if account_id: params["account_id"] = account_id
        return self._request("GET", "/api/v1/internal/wechat-mp/search-account",
                             params=params)["data"]

    # ── 外部 (无需登录) ──
    def kuaishou_parse_video(self, video_url):
        return self._request("GET", "/api/v1/external/kuaishou/parse-video",
                             params={"video_url": video_url})["data"]

    def kuaishou_video_download(self, video_url, quality="hd"):
        return self._request("GET", "/api/v1/external/kuaishou/video-download",
                             params={"video_url": video_url, "quality": quality})["data"]


class CollectorError(Exception):
    def __init__(self, code, message, request_id=""):
        self.code = code
        self.request_id = request_id
        super().__init__(f"[{code}] {message} (request_id={request_id})")


# ── 使用示例 ──
if __name__ == "__main__":
    import os
    client = CollectorClient(
        base_url=os.environ.get("API_BASE", "http://127.0.0.1:8000"),
        token=os.environ["API_TOKEN"],
    )

    # 1. 列出快手账号
    accounts = client.list_accounts(platform="kuaishou")
    print(f"快手账号: {len(accounts['accounts'])} 个")

    # 2. 启动扫码
    # sid, qr_b64 = client.start_qr_login("wechat_mp")
    # result = client.wait_qr_login(sid)
    # print(result)

    # 3. 调数据
    if accounts["accounts"]:
        aid = accounts["accounts"][0]["account_id"]
        stats = client.kuaishou_follower_stats(aid)
        print(f"粉丝统计: {stats}")
```

### 8.2 JavaScript (Node.js + axios)

```javascript
const axios = require('axios');

class CollectorClient {
  constructor(baseUrl, token, timeout = 30000) {
    this.baseUrl = baseUrl.replace(/\/$/, '');
    this.client = axios.create({
      baseURL: this.baseUrl,
      headers: { Authorization: `Bearer ${token}` },
      timeout,
      // 关键: 避免 ALL_PROXY (socks) 干扰
      proxy: false,
    });
  }

  async _request(method, path, options = {}) {
    try {
      const r = await this.client.request({ method, url: path, ...options });
      return r.data;
    } catch (e) {
      if (e.response) {
        const body = e.response.data;
        throw new CollectorError(
          e.response.status,
          body.code || 0,
          body.message || e.message,
          body.request_id || ''
        );
      }
      throw e;
    }
  }

  // 账号
  listAccounts({ platform, page = 1, pageSize = 20 } = {}) {
    return this._request('GET', '/api/v1/accounts', {
      params: { platform, page, page_size: pageSize }
    });
  }

  importCookie(platform, cookie, nickname = '') {
    return this._request('POST', '/api/v1/accounts/import-cookie', {
      data: { platform, cookie, nickname }
    });
  }

  // 扫码
  async startQrLogin(platform) {
    const d = await this._request('POST', '/api/v1/auth/qrcode', {
      data: { platform }
    });
    return d.data;  // { session_id, qrcode_base64, ... }
  }

  async pollQrLogin(sessionId) {
    const d = await this._request('GET', '/api/v1/auth/poll', {
      params: { session_id: sessionId }
    });
    return d.data;
  }

  async waitQrLogin(sessionId, timeoutMs = 180000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const d = await this.pollQrLogin(sessionId);
      if (['confirmed', 'expired', 'error'].includes(d.status)) return d;
      await new Promise(r => setTimeout(r, 2000));
    }
    return { status: 'timeout' };
  }

  // 平台
  kuaishouFollowerStats(accountId) {
    return this._request('GET', '/api/v1/internal/kuaishou/follower-stats', {
      params: { account_id: accountId }
    });
  }

  kuaishouParseVideo(videoUrl) {
    return this._request('GET', '/api/v1/external/kuaishou/parse-video', {
      params: { video_url: videoUrl }
    });
  }
}

class CollectorError extends Error {
  constructor(httpStatus, code, message, requestId) {
    super(`[HTTP ${httpStatus} code=${code}] ${message} (request_id=${requestId})`);
    this.httpStatus = httpStatus;
    this.code = code;
    this.requestId = requestId;
  }
}

// 使用
(async () => {
  const c = new CollectorClient('http://127.0.0.1:8000', process.env.API_TOKEN);
  const r = await c.listAccounts({ platform: 'kuaishou' });
  console.log('快手账号:', r.data.accounts.length);
})();
```

### 8.3 curl 速查

```bash
TOKEN="your-token-here"
API="http://127.0.0.1:8000"

# 列出账号
curl -s -H "Authorization: Bearer $TOKEN" "$API/api/v1/accounts" | jq

# 筛选抖音活跃账号
curl -s -H "Authorization: Bearer $TOKEN" \
  "$API/api/v1/accounts?platform=douyin&status=active" | jq

# 快速导入快手 cookie
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"platform":"kuaishou","cookie":"passToken=xxx;userId=123;kuaishou.web.cp.api_st=yyy"}' \
  "$API/api/v1/accounts/import-cookie" | jq

# 启动公众号扫码
SID=$(curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"platform":"wechat_mp"}' "$API/api/v1/auth/qrcode" | jq -r '.data.session_id')
echo "扫码 session: $SID"
# 轮询
curl -s -H "Authorization: Bearer $TOKEN" "$API/api/v1/auth/poll?session_id=$SID" | jq

# 调快手数据
curl -s -H "Authorization: Bearer $TOKEN" \
  "$API/api/v1/internal/kuaishou/follower-stats?account_id=acc_xxx" | jq

# 搜索小红书笔记
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"keyword":"美食","page":1,"page_size":5}' \
  "$API/api/v1/internal/xiaohongshu/search/note" | jq
```

---

## 9. 本地扫码登录 helper

> **问题**: 服务端 (尤其 Docker 部署) 的 IP 经常被快手/抖音 CDN 标记为风控,服务端 QR 流程拿不到有效二维码。
> **方案**: 用本地 Chrome 扫码,自动提取 cookie 上传到服务端。

### 9.1 安装 helper 依赖

```bash
# helper 已装好, 只需:
playwright install chromium
pip install playwright-stealth
```

### 9.2 使用

```bash
# 1. 设置 token (从 .env 或服务端日志)
export API_TOKEN=your-token

# 2. 扫码登录快手
python tools/local_qr_login.py kuaishou --nickname 我的快手号

# 扫码登录抖音
python tools/local_qr_login.py douyin --nickname 公司抖音号
```

helper 会:
1. 启动本地 Chromium (可见)
2. 打开平台登录页
3. 你用手机 APP 扫码
4. 脚本自动检测登录成功
5. 提取 cookie 调 `/api/v1/accounts/import-cookie`
6. 服务端探活 + 入库

**参数**:
- `--keep-open`: 扫码后不自动关闭 (调试用)
- `--api <url>`: 自定义 API 地址
- `--token <token>`: 显式传 API_TOKEN (默认读 `API_TOKEN` 环境变量)

---

## 10. 架构概览

```
unify-collector-api/
├── app/
│   ├── main.py              FastAPI 入口 + lifespan
│   ├── config.py            Pydantic Settings (从 .env 读)
│   ├── router.py            路由聚合
│   │
│   ├── api/                 跨平台统一 API
│   │   ├── accounts.py      账号 CRUD (import / import-cookie / list / health)
│   │   └── auth.py          统一扫码 (qrcode / poll / cancel)
│   │
│   ├── core/                基础设施
│   │   ├── account/         Registry / Repository / Patrol / 平台 KeepAlive 策略
│   │   ├── crypto.py        Fernet 凭据加密 (启动硬性要求)
│   │   ├── middleware.py    RequestId / RateLimit (X-RateLimit-* + Retry-After)
│   │   ├── metrics.py       14 个 Prometheus 指标
│   │   ├── qr_manager.py    扫码登录会话管理 (Browser + API 双模式)
│   │   ├── security.py      APIAuth 中间件 (Bearer + HMAC + 白名单)
│   │   ├── ssrf.py          URL 校验 (host 白名单 + 私网 IP 拒绝)
│   │   ├── webhook.py       事件推送 + DLQ + 启动重放
│   │   └── context.py       request_id contextvars
│   │
│   └── models/
│       └── common.py        Pydantic 模型 + ok() 工厂 + 错误码
│
├── platforms/               各平台实现
│   ├── wechat_mp/           微信公众号 (浏览器 + Playwright)
│   ├── wechat_channels/     视频号 (浏览器 + SDK)
│   ├── douyin/              抖音 (a-bogus 签名 + 浏览器)
│   ├── douyin_live/         抖音直播
│   ├── bilibili/            B 站 (纯 API, 无浏览器)
│   ├── kuaishou/            快手 (浏览器 + Playwright 单例)
│   ├── xiaohongshu/         小红书 (Spider_XHS 签名 + 浏览器)
│   └── _stubs/              留桩 (wechat-service / wecom)
│
├── tools/                   开发辅助
│   └── local_qr_login.py    本地扫码登录 helper
│
├── libs/                    第三方依赖
│   ├── Spider_XHS-master/   小红书签名
│   └── wx_video_sdk/        视频号 SDK
│
├── data/                    运行时数据 (持久化, 不入库)
│   ├── accounts.db          账号 DB
│   ├── webhook_dlq.jsonl    Webhook 失败重试队列
│   ├── logs/                日志
│   └── cookies/             cookie 缓存
│
├── tests/                   测试 (不入镜像)
├── docs/                    文档
├── Dockerfile               生产镜像
└── .env                     配置 (不入库)
```

### 数据流 (以"扫码登录 → 调数据"为例)

```
[用户浏览器/手机] 
   ↓ 扫 QR
[QR Manager] → 启动 Playwright / API poll
   ↓ 成功
[Registry] ← 加密 cookie (Fernet)
   ↓ 用户调 /api/v1/internal/{platform}/*
[平台 Client] → 读 cookie → 加签 → 调平台 API
   ↓ 成功
[JSON envelope] → 返回用户
```

---

## 11. 生产部署

### 11.1 Docker (推荐)

```bash
# 1. 生成密钥
export API_TOKEN=$(openssl rand -hex 32)
export CREDENTIAL_FERNET_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")

# 2. 构建镜像
docker build -t unify-collector-api:1.0.0 .

# 3. 启动
docker run -d --name collector \
  --restart unless-stopped \
  -p 8000:8000 \
  --memory 4g \
  -e API_TOKEN=$API_TOKEN \
  -e CREDENTIAL_FERNET_KEY=$CREDENTIAL_FERNET_KEY \
  -e TZ=UTC \
  -e LANG=C.UTF-8 \
  -e ALLOWED_HOSTS=api.example.com \
  -e TRUSTED_PROXIES=10.0.0.1,127.0.0.1 \
  -v /var/lib/collector/data:/data \
  unify-collector-api:1.0.0
```

镜像已含:
- Python 3.11 + 所有依赖
- Chromium + 系统库 (libnss3, libgbm 等)
- 中文字体 (fonts-noto-cjk)
- Node.js (小红书签名依赖)
- tzdata (时区)

### 11.2 docker-compose

`docker-compose.yml`:
```yaml
version: "3.9"
services:
  api:
    build: .
    image: unify-collector-api:1.0.0
    restart: unless-stopped
    ports: ["8000:8000"]
    environment:
      API_TOKEN: "${API_TOKEN:?required}"
      CREDENTIAL_FERNET_KEY: "${CREDENTIAL_FERNET_KEY:?required}"
      TZ: UTC
      LANG: C.UTF-8
      ALLOWED_HOSTS: "api.example.com"
      TRUSTED_PROXIES: "10.0.0.1,127.0.0.1"
      ALERT_WEBHOOK_URL: "${ALERT_WEBHOOK_URL:-}"
      WEBHOOK_SECRET: "${WEBHOOK_SECRET:-}"
    volumes:
      - api-data:/data
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
    logging:
      driver: json-file
      options: { max-size: "50m", max-file: "7" }
    deploy:
      resources:
        limits: { memory: 4G, cpus: "2.0" }

volumes:
  api-data:
```

### 11.3 反向代理 (nginx)

```nginx
server {
    listen 80;
    server_name api.example.com;
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    server_name api.example.com;

    ssl_certificate     /etc/ssl/certs/example.com.pem;
    ssl_certificate_key /etc/ssl/private/example.com.key;

    client_max_body_size 10M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_read_timeout 120s;  # 平台 API 慢, 允许长 timeout
    }
}
```

启动服务时记得:
```bash
export TRUSTED_PROXIES="<nginx IP>"
```

### 11.4 K8s

最小化 deployment:
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: collector
spec:
  replicas: 1  # 单 worker (模块级单例)
  selector:
    matchLabels: { app: collector }
  template:
    metadata:
      labels: { app: collector }
    spec:
      containers:
      - name: api
        image: unify-collector-api:1.0.0
        ports: [{ containerPort: 8000 }]
        env:
        - name: API_TOKEN
          valueFrom: { secretKeyRef: { name: collector-secret, key: api-token } }
        - name: CREDENTIAL_FERNET_KEY
          valueFrom: { secretKeyRef: { name: collector-secret, key: fernet-key } }
        - name: ALLOWED_HOSTS
          value: "api.example.com"
        livenessProbe:
          httpGet: { path: /livez, port: 8000 }
          initialDelaySeconds: 60
          periodSeconds: 30
        readinessProbe:
          httpGet: { path: /readyz, port: 8000 }
          initialDelaySeconds: 30
          periodSeconds: 10
        resources:
          requests: { memory: "1Gi", cpu: "500m" }
          limits:   { memory: "4Gi", cpu: "2"  }
        volumeMounts:
        - name: data
          mountPath: /data
      volumes:
      - name: data
        persistentVolumeClaim: { claimName: collector-data }
```

> ⚠ **不要** `--replicas > 1` — patrol / qr / webhook 是模块级单例,多副本会重复执行。

---

## 12. 故障排查 FAQ

### Q1: 启动报 `RuntimeError: CREDENTIAL_FERNET_KEY 未配置`
**A**: 生产必填。生成:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
写入 `.env`:
```
CREDENTIAL_FERNET_KEY=<输出>
```

### Q2: 401 "API_TOKEN 未配置" 或 "Token 无效"
**A**: 
- `API_TOKEN` 没设或值是 `change-me-in-production` → 设自己的 32+ 字符 token
- `Authorization` header 没传 → 加 `-H "Authorization: Bearer $TOKEN"`
- token 拼写错 → 重设

### Q3: 429 限流
**A**: 响应头有 `Retry-After: 60`,等 60 秒再试。生产考虑:
- 提高 `API_RATE_LIMIT_PER_MIN` (如果客户端正常流量大)
- 多 IP / 多 token 分散

### Q4: 平台 QR 启动后看到 "[201796964]请求不合法" 页面
**A**: 平台 anti-bot 拦截了自动化浏览器。**生产 IP 通常没事**,沙箱 IP 才会触发。
- 部署到生产 IP
- 或用 [§9 本地扫码 helper](#9-本地扫码登录-helper)

### Q5: 抖音 `/api/v1/internal/douyin/video-list` 返 40001 "无法获取 sec_uid"
**A**: cookie 里没 sec_uid,服务 fallback 到首页抓。sandbox IP 拒抖音首页,生产 IP 正常。
- **临时方案**: 手动设置 `identity.sec_uid` 后再 import
- **生产方案**: 部署到非风控 IP

### Q6: 小红书 search/note 25 秒
**A**: 首次调用启动 Playwright Chromium,后续复用单例会快 (<1s)。如果是持续 25s,可能 Playwright 启动失败,看 log:
```bash
grep "playwright" data/logs/api.log
```

### Q7: 公众号文章下载到 `~/Documents/wechat_articles/`
**A**: 默认路径,改 `OUTPUT_ROOT` 环境变量:
```bash
export OUTPUT_ROOT=/data/wechat_articles
```

### Q8: 平台 cookie 频繁过期 (每天)
**A**: 平台反爬升级:
- 启用 `playwright-stealth` (helper 已自动启用)
- 减少并发 (太多账号同时操作触发风控)
- 配置代理 (注意:代理出口 IP 不能是云厂商,会被风控)
- 观察 `data/webhook_dlq.jsonl` 看失败模式

### Q9: `data/accounts.db` 文件被锁
**A**: SQLite 已在 P1-10 改为 WAL 模式,正常情况不会锁。如果还锁:
- 检查是否有其他进程打开 (lsof `data/accounts.db`)
- 不要在 NFS / 网络盘上跑 SQLite

### Q10: Prometheus 抓不到 /metrics
**A**: 确认 scrape config:
```yaml
scrape_configs:
  - job_name: collector
    static_configs:
      - targets: ['collector:8000']
    metrics_path: /metrics
```

### Q11: Docker 镜像内 Chrome 中文截图是 □□
**A**: 镜像已装 `fonts-noto-cjk`,但如果用旧镜像,重建:
```bash
docker build --no-cache -t unify-collector-api:1.0.0 .
```

### Q12: webhook 事件丢了
**A**: 看 `data/webhook_dlq.jsonl`:
- 启动时会重放 DLQ (P0-8)
- 队列满会写 DLQ 而非丢
- 服务端在 `ALERT_WEBHOOK_URL` 配置且通

### Q13: `request_id` 在 5xx 响应里是空
**A**: 业务 envelope 一定有,FastAPI 422 校验错误没有。检查 envelope 内层 `request_id`。

### Q14: 怎么快速重置某个账号状态?
```bash
# 改 status 字段 (kuaishou 暂无 reset 端点, 只能直接改 DB)
sqlite3 data/accounts.db "UPDATE accounts SET status='active' WHERE account_id='acc_xxx';"

# 抖音 / 视频号: 有 reset-circuit-break 端点
curl -X POST -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/api/v1/internal/douyin/accounts/acc_xxx/reset-circuit-break

# 抖音 / 视频号: 有 refresh 端点
curl -X POST -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/api/v1/internal/douyin/accounts/acc_xxx/refresh
```

---

## 13. 附录

### 13.1 目录约定

- `data/` 运行时生成, 持久化, **不入库** (有 .gitignore)
- `data/accounts.db` 主数据库 (SQLite)
- `data/webhook_dlq.jsonl` webhook 死信 (启动重放)
- `data/logs/api.log.*` 日志 (按天 rotate, 7 天保留)
- `data/cookies/` Playwright 缓存
- `libs/` 第三方 SDK 源码 (构建时 npm install)
- `tests/` 测试脚本 (不入镜像)
- `tools/` 开发者辅助脚本

### 13.2 监控关键指标

`/metrics` 暴露的指标 (源: `app/core/metrics.py`):

> **注意**: 指标是**懒注册**模式,只有在第一次被 `inc/set/observe` 调用时才出现在 `/metrics` 输出中。下面列出的是代码中定义的全部指标,实际能在 Prometheus 抓到的取决于哪些业务路径被走过。

**HTTP 层** (2, 服务启动即触发):
- `http_requests_total{method,route,status}` — HTTP 请求计数 (Counter)
- `http_request_duration_seconds{method,route}` — 延迟直方图 (Histogram)

**QR 扫码** (5, 首次扫码触发):
- `qr_sessions_created_total{platform,mode}` — QR 会话创建 (Counter)
- `qr_sessions_confirmed_total{platform}` — 扫码确认 (Counter)
- `qr_sessions_expired_total{platform,reason}` — 过期 (Counter)
- `qr_session_duration_seconds{platform,outcome}` — 扫码耗时 (Histogram)
- `qr_sessions_active{platform}` — 当前活跃 QR 数 (Gauge, 由 `set_qr_active` 更新)

**账号保活** (3, 首次巡检触发):
- `account_keepalive_attempts_total{platform,outcome}` — 保活尝试 (Counter, outcome=success/fail/timeout/freq_control)
- `platform_upstream_latency_seconds{platform,endpoint}` — 上游延迟 (Histogram)
- `platform_upstream_errors_total{platform,code}` — 上游错误 (Counter)

**账号状态** (1, 调 `set_accounts_by_status` 触发):
- `accounts_total{platform,status}` — 各状态账号数 (Gauge)

**认证** (1, 错 token 触发):
- `auth_failures_total{reason}` — 认证失败 (Counter)

**进程** (2, 调 `update_process_metrics` 触发,目前未自动调用):
- `process_resident_memory_bytes` — 内存占用 (Gauge)
- `process_open_fds` — 打开文件描述符 (Gauge)

### 13.3 相关文档

- [docs/api-reference.md](docs/api-reference.md) — 业务字段详细说明
- [Dockerfile](Dockerfile) — 镜像构建详情
- `/openapi.json` (服务启动后) — 完整 schema

### 13.4 License

Internal use only.

---

**文档版本**: 2026-06-16 · **代码版本**: 1.0.0 · **总端点数**: 130
#   c o l l e c t o r - a p i  
 