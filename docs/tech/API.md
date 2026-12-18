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
| `POST` | `/api/books/split-preview` | 上传整本（TXT/MD/EPUB/DOCX）预览自动拆章结果，不落盘 |
| `POST` | `/api/books/import` | 整本导入：自动拆章落盘 + 可选批量入队 |
| `GET` | `/api/books?ip_id=` | 已导入书籍列表（含任务进度汇总） |
| `GET` | `/api/books/{ip_id}/{book_id}` | 书籍详情：章节 + 每章任务状态/音频路径 |
| `POST` | `/api/books/{ip_id}/{book_id}/enqueue` | 重新/补入队（默认跳过已有音频与排队中任务） |
| `GET` | `/api/books/{ip_id}/{book_id}/export.zip` | 打包已产出章节音频 + `book.json` |
| `GET` | `/api/audio/export.zip?ip_id=&book_id=` | 批量打包某 IP（或指定书籍）已产出的全部音频 zip（含 `manifest.json`） |
| `GET` | `/api/audio/merged.mp3?ip_id=&book_id=` | 用 ffmpeg 按顺序把已产出音频合并成单个 MP3 |
| `POST` | `/api/uploads` | multipart 上传文稿（.md/.txt 直入；.epub 自动拆章走整本流程），可选入队 |
| `POST` | `/api/compose` | JSON 粘贴文本 → 落盘文稿并异步入队（工厂页口述） |
| `POST` | `/api/preview` | 合成前短片试听（截断正文，默认 edge，返回 mp3，不入队） |
| `POST` | `/api/produce` | **同步**产出一集（CLI / MCP） |
| `POST` | `/api/jobs/produce` | **异步**投递一集 |
| `POST` | `/api/jobs/produce-batch` | 目录/路径列表批量入队（已有音频默认跳过） |
| `GET` | `/api/jobs?status=&ip_id=&book_id=&limit=` | 任务列表（支持按状态 / IP / 书籍筛选） |
| `GET` | `/api/jobs/{job_id}` | 查询任务状态 |

音频命名：与源文稿 **stem** 相同（如 `ch03-夜雨.mp3`），不再固定 `episode.mp3`。

### Book import（整本导入）

支持 `.txt` / `.md` / `.markdown` / `.epub` / `.docx`，≤ 30 MB。自动拆章规则：

- EPUB：按 OPF spine 文档 + 标题切分（最可靠）
- DOCX：按 `Heading 1..6` 样式切分
- Markdown：按重复出现的标题层级切分
- TXT：按「第X章/回/卷/节/篇」「Chapter N」「序章/前言/楔子/尾声…」等标题行切分；无章节标题则整本作为单章

```bash
# 先预览拆章
curl -X POST http://127.0.0.1:8091/api/books/split-preview \
  -F file=@整本书.epub

# 导入并批量入队（front matter 自动写入 episode_id / title / rights / book_id）
curl -X POST http://127.0.0.1:8091/api/books/import \
  -F ip_id=demo-reader -F rights_kind=public_domain -F rights_source=公版 \
  -F enqueue=true -F tts_provider=edge -F file=@整本书.epub

# 查询整本进度
curl http://127.0.0.1:8091/api/books/demo-reader/<book_id>

# 全部完成后打包取走章节音频
curl -OJ http://127.0.0.1:8091/api/books/demo-reader/<book_id>/export.zip
```

返回包含 `book_id` / `chapters`（每章 `episode_id`、`status`、`job_id`、`audio_path`）/ `jobs`（`queued`/`running`/`succeeded`/`failed`/`pending`）/ `queued_count` / `skipped_count`。  
`rights_kind` 仅接受 `original` / `public_domain` / `licensed`；章节文稿落在 `data/uploads/books/<ip>/<book_id>/`。  
可用 `GET /api/episodes/{ip_id}/{episode_id}/audio` 逐章试听；相同章节重复入队会跳过 `audio_exists` 或 `job_pending`。

### Bulk download / merge（批量下载与合并单文件）

不用逐集点「下载」：按 `ip_id` 一次性取走该 IP 下所有已产出的音频，或带 `book_id` 只取某本书的章节音频。

```bash
# 打包当前 IP 全部已产出音频（zip 内含音频 + manifest.json）
curl -OJ "http://127.0.0.1:8091/api/audio/export.zip?ip_id=demo-reader"

# 只打包某本书（按章节顺序）
curl -OJ "http://127.0.0.1:8091/api/audio/export.zip?ip_id=demo-reader&book_id=<book_id>"

# 合并为单个 MP3（需要本机 ffmpeg）
curl -OJ "http://127.0.0.1:8091/api/audio/merged.mp3?ip_id=demo-reader&book_id=<book_id>"
```

- 书籍维度按 `book.json` 章节顺序输出；IP 维度按节目创建时间/`episode_id` 排序。
- zip 里音频文件名与源文稿 stem 一致，重名时自动加 `episode_id` 前缀；`manifest.json` 记录每集 `episode_id` / `title` / `file` / `bytes`。
- 合并走 ffmpeg concat filter，统一重采样为 44.1kHz 立体声 MP3（128kbps），章节头尾直接衔接。
- 没有任何已产出音频 → **404**；本机缺少 ffmpeg 合并时 → **400**。
- 工厂页「最近任务」右上角有「打包下载全部音频」「合并为单个 MP3」两个按钮，作用于当前选中的 IP。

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
python -m app.cli import-book --ip <id> --file <整本.txt|.md|.epub|.docx> --rights-kind original|public_domain|licensed [--tts edge|mock] [--force] [--split-only] [--no-wait]
python -m app.cli list [--ip <id>] [--status produced] [--json]
python -m app.cli show --ip <id> --episode <ep>
python -m app.cli rights-check --manuscript <path>
python -m app.cli status --ip <id> --episode <ep> --to <status> [--platform-url URL]
```

CLI 仍走同步 `produce_episode`（不经 job 队列）。

## 3. 状态机

见 [`../prd/01-domain-model.md`](../prd/01-domain-model.md)；实现 `app/services/status.py`。
