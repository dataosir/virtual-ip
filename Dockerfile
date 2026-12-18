# virtual-ip — 一键可跑的朗读工厂（含 ffmpeg）
FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY ips/ ips/
COPY sample-content/ sample-content/
COPY static/ static/
COPY assets/ assets/
COPY .env.example .env.example

RUN mkdir -p data/exports data/uploads assets/voices

ENV HOST=0.0.0.0 \
    PORT=8091 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

EXPOSE 8091

# 本地 compose 会把 ./data 挂进来；默认以 root 跑避免宿主机目录写权限问题。
# 公网部署请自行收紧用户与鉴权（见 docs/guides/DOCKER.md）。

HEALTHCHECK --interval=20s --timeout=5s --start-period=25s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8091}"]
