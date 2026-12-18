# Docker 一键跑 · virtual-ip

适合已有 Docker 的同事：环境隔离、可复制。

**不会 Docker？** 请改用更简单的双击启动 → [SIMPLE_START.md](SIMPLE_START.md)（Mac `一键启动.command` / Windows `start.bat`）。

## 前提

- 已安装并**打开** [Docker Desktop](https://www.docker.com/products/docker-desktop/)（或 Docker Engine + Compose 插件）
- 本机能访问外网（默认 `edge-tts` 调微软语音；也可用 `.env` 切到 qwen 等）

菜单栏鲸鱼图标亮起后再执行下面命令；未启动引擎时 `docker compose` 会报错。

## 启动

在仓库根目录：

```bash
# 推荐
make docker-up

# 或手动
cp -n .env.example .env
docker compose up -d --build
# 若只有旧版 CLI：docker-compose up -d --build
```

打开：

- 工厂页：http://127.0.0.1:8091/
- 接口文档：http://127.0.0.1:8091/docs （compose 默认 `ENABLE_DOCS=1`）

等价 Make：

```bash
make docker-up      # 构建并后台启动
make docker-logs    # 看日志
make docker-down    # 停止并删容器
```

## 数据落在哪

| 宿主机路径 | 容器内 | 用途 |
|------------|--------|------|
| `./data` | `/app/data` | 任务库、导出音频、上传书籍 |
| `./ips` | `/app/ips`（只读） | IP 人设 YAML |

停容器不会丢音频；删目录 `data/` 才会清空。

## 常用命令

```bash
docker compose ps
docker compose logs -f virtual-ip
docker compose restart virtual-ip
docker compose down
```

改代码后要重建镜像：

```bash
docker compose up -d --build
```

## 配置

优先读仓库根目录 `.env`（没有也能跑，用镜像默认值）。

常用项：

| 变量 | 默认 | 说明 |
|------|------|------|
| `PORT` | `8091` | 宿主机映射端口 |
| `JOB_WORKER_COUNT` | `4` | 并行合成线程 |
| `TTS_SEGMENT_CONCURRENCY` | `3` | 单章内初始并发 TTS 段数（edge/qwen） |
| `TTS_SEGMENT_CONCURRENCY_MIN` / `MAX` | `1` / `8` | 自适应并发下/上限 |
| `TTS_ADAPTIVE_CONCURRENCY` | `true` | 成功逐步加并发、失败减半；`false` 固定为 `TTS_SEGMENT_CONCURRENCY` |
| `TTS_CACHE_ENABLED` | `true` | 分段音频缓存开关 |
| `TTS_CACHE_DIR` | `DATA_DIR/tts_cache` | 缓存目录；容器内需位于持久化卷以跨重启复用 |
| `TTS_CACHE_MAX_MB` / `TTS_CACHE_TTL_DAYS` | `2048` / `30` | 缓存容量与过期清理（0 表示不按该维度清理） |
| `TTS_PROVIDER` | `edge` | `edge` / `qwen` / `mock` |
| `ENABLE_DOCS` | `1`（compose） | 是否开 `/docs` |

付费引擎示例（写入 `.env` 后 `docker compose up -d`）：

```bash
TTS_PROVIDER=qwen
TTS_FALLBACK=edge
DASHSCOPE_API_KEY=sk-xxx
```

## 公网 / 给外人远程用

本 compose **默认绑定本机、文档开启、无强鉴权**，只适合本机或信任局域网。

若要暴露到公网，至少：

1. `.env` 中设置长随机 `API_AUTH_TOKEN`、`API_AUTH_REQUIRED=1`、`API_AUTH_COOKIE_SECURE=1`
2. `ENABLE_DOCS=0`
3. `APP_ENV=production`
4. 前面加 HTTPS 反代（Nginx / Caddy），不要裸奔

详见 `docs/tech/API.md` 鉴权一节。

## 故障排查

| 现象 | 处理 |
|------|------|
| 端口占用 | `PORT=8092 docker compose up -d` |
| 健康检查失败 | `docker compose logs -f`；确认本机能访问微软语音或改 `TTS_PROVIDER=mock` 先验流程 |
| 合成很慢 | 属正常（按章排队）；可调大 `JOB_WORKER_COUNT`（如 6） |
| Apple Silicon 构建慢 | 首次拉 `python:3.12-slim` 需等镜像下载完成 |
