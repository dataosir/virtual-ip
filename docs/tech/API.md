# HTTP / CLI 契约

> 版本：**0.5.0+**（工厂页上传 / 批量 / 按文件名命名）。CLI / HTTP / MCP 字段同构。  
> 默认基址：`http://127.0.0.1:8091`

## 1. HTTP

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/health` | `jobs` · `voices` · `reading_presets` · `tts_providers` · `tts`（active/fallback/cosyvoice） |
| `GET` | `/api/ips` | IP id 列表 |
| `GET` | `/api/statuses` | 状态枚举 + 合法迁移表 |
| `GET` | `/api/episodes?ip_id=&status=` | 列表 |
| `GET` | `/api/episodes/{ip_id}/{episode_id}` | 详情 |
| `GET` | `/api/episodes/{ip_id}/{episode_id}/audio` | 试听；`?download=1` 附件下载（真实文件名） |
| `GET` | `/api/episodes/{ip_id}/{episode_id}/export.zip` | 导出包 zip |
| `GET` | `/api/episodes/{ip_id}/{episode_id}/upload-guide` | `netease-upload.md` |
| `PATCH` | `/api/episodes/{ip_id}/{episode_id}/status` | 迁移状态 |
| `POST` | `/api/rights/check` | 文稿权利预检 |
| `POST` | `/api/uploads` | multipart 上传已切好文稿，可选入队 |
| `POST` | `/api/compose` | JSON 粘贴文本 → 落盘文稿并异步入队（工厂页口述） |
| `POST` | `/api/preview` | 合成前短片试听（截断正文，默认 edge，返回 mp3，不入队） |
| `POST` | `/api/produce` | **同步**产出一集（CLI / MCP） |
| `POST` | `/api/jobs/produce` | **异步**投递一集 |
| `POST` | `/api/jobs/produce-batch` | 目录/路径列表批量入队（已有音频默认跳过） |
| `GET` | `/api/jobs` | 任务列表 |
| `GET` | `/api/jobs/{job_id}` | 查询任务状态 |

音频命名：与源文稿 **stem** 相同（如 `ch03-夜雨.mp3`），不再固定 `episode.mp3`。

### Compose（粘贴文本）

```json
POST /api/compose
{
  "ip_id": "demo-reader",
  "text": "雨停之后，巷口又响起卖豆浆的吆喝。",
  "reading_style": "gentle_girl"
}

→ { "ok": true, "job_id": "…", "manuscript_path": "…", "title": "…" }
```

正文写入 `data/uploads/<ip>/`（带 rights front matter），再异步入队；与上传文件共用任务列表。

### Preview（合成前试听）

```json
POST /api/preview
{
  "ip_id": "demo-reader",
  "text": "雨停之后，巷口又响起卖豆浆的吆喝。",
  "reading_style": "gentle_girl"
}

→ audio/mpeg（约前 120 字；默认 edge，快）
```

不入队、不写导出包；工厂页「试听」按钮用此接口。

### Produce（同步）

```json
POST /api/produce
{
  "ip_id": "demo-reader",
  "manuscript_path": "sample-content/ep01-gongban-duanwen.md",
  "tts_provider": "mock",
  "reading_style": "warm_friend"
}
```

可选 `voice_id` / `reading_style`（`gentle_girl` | `warm_friend` | `literary` | `neutral`；空则用 IP YAML `prosody.preset`）。  
成功时 `status` 恒为 `produced`。长文会阻塞 HTTP；Web 试听台请用异步 jobs。

### Produce job（异步）

```json
POST /api/jobs/produce
{
  "ip_id": "demo-reader",
  "manuscript_path": "sample-content/ep01-gongban-duanwen.md",
  "reading_style": "warm_friend"
}

→ { "job_id": "…", "status": "queued" }

GET /api/jobs/{job_id}
→ status: queued | running | succeeded | failed
```

进程内单 worker 串行执行；成功时含 `episode_id` / `audio_path`；失败时含 `error`。  
`GET /api/health` 的 `jobs` 为各状态计数；`reading_presets` 为工厂页可选朗读风格。

### Status

```json
PATCH /api/episodes/demo-reader/ep01/status
{
  "status": "uploaded",
  "platform_url": "https://music.163.com/#/dj?id=1"
}
```

非法迁移或 `uploaded` 缺 URL → **400**。

### Rights check

```json
POST /api/rights/check
{ "manuscript_path": "sample-content/ep00-blocked-unauthorized.md" }
```

返回 `{ "ok": false, "reason": "…" }`（HTTP 仍 200，业务 ok 在 body）。

## 2. CLI

```bash
python -m app.cli produce --ip <id> --manuscript <path> [--tts edge|mock]
python -m app.cli list [--ip <id>] [--status produced] [--json]
python -m app.cli show --ip <id> --episode <ep>
python -m app.cli rights-check --manuscript <path>
python -m app.cli status --ip <id> --episode <ep> --to <status> [--platform-url URL]
```

CLI 仍走同步 `produce_episode`（不经 job 队列）。

## 3. 状态机

见 [`../prd/01-domain-model.md`](../prd/01-domain-model.md)；实现 `app/services/status.py`。
