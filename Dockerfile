# unify-collector-api Dockerfile — Linux 生产部署 (P0-6 + P1-13 修复版)
# 基础镜像已含 Chromium + 系统库 + Node.js + Python

FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy

# P0-6: 删 chromium-1163 硬编码,改用 PLAYWRIGHT_BROWSERS_PATH (自动找最新)
# P1-13: 加 TZ / LANG / LC_ALL 一致性
ENV TZ=UTC \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DATA_DIR=/data

WORKDIR /app

# P1-13: 先装中文字体 (公众号/小红书/抖音截图 + 微信接口 UA) + tzdata (时区)
#         + Node.js (抖音 a_bogus + 小红书 signature 依赖)
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-noto-cjk \
        fonts-noto-color-emoji \
        tzdata \
        nodejs \
        npm \
        curl \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

# 先装 Python 依赖,利用 Docker 层缓存
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 小红书签名依赖 (Spider_XHS-master 签名脚本)
COPY libs/Spider_XHS-master /app/libs/Spider_XHS-master
RUN cd /app/libs/Spider_XHS-master && \
    if [ -f package.json ]; then \
      npm install --omit=dev --no-audit --no-fund 2>&1 | tail -5; \
    fi

# 应用代码
COPY . /app

# P0-6: 非 root 用户,但**不要** chown /ms-playwright (基础镜像只读层,setuid sandbox 需要 root 保留)
#       只 chown 自己创建的文件
RUN useradd -m -u 1000 appuser && \
    mkdir -p /data/logs /data/credentials /data/screenshots && \
    chown -R appuser:appuser /app /data
USER appuser

# P0-6: 不在 Dockerfile 声明 VOLUME (由 compose / k8s 决定 bind mount)
# VOLUME ["/data"]

# 健康检查（30s 间隔,start_period 60s 给 Playwright 启动留时间）
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

EXPOSE 8000

# P0-6: 启动加 --proxy-headers,支持反代透传真实 IP (配合 X-Forwarded-For)
#       单 worker 因为模块级单例 (patrol/qr/webhook);多 worker 需 Redis 共享状态
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--proxy-headers"]
