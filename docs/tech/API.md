# HTTP / CLI 契约

> 版本：**0.5.0+**（工厂页上传 / 批量 / 按文件名命名）。CLI / HTTP / MCP 字段同构。  
> 默认基址：`http://127.0.0.1:8091`  
> 访问鉴权：配置 `API_AUTH_TOKEN` 后，除公开接口外的 `/api/*` 需带 `X-API-Key` / `Authorization: Bearer` 或先登录获得会话 Cookie。

## 1. HTTP

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/tasks` | 任务管理页（全部任务摘要、分页、筛选、基础信息与重试入口） |
| `GET` | `/api/auth/status` | 鉴权状态（是否启用 / 当前是否已登录） |
| `POST` | `/api/auth/login` | 令牌换取 `HttpOnly` 会话 Cookie（`{token}`） |
| `POST` | `/api/auth/logout` | 清除会话 Cookie |
| `GET` | `/api/health` | 公开仅返回 `status/version`；已登录/未启用鉴权时返回 `jobs` · `voices` · `voice_choices` · `reading_presets` · `tts_providers` · `tts`（安全配置态，无内部地址/路径、不探活） |
| `GET` | `/api/ips` | IP 列表：`ips`（id 数组）+ `items`（含 `display_name` / `voice_id`）+ `voice_labels`（edge 音色中文名） |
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
| `GET` | `/api/books/export.zip?ip_id=` | 把当前 IP 下所有已完成书籍按书名分目录打包为一个 zip（含章节音频、封面与 `book.json`） |
| `GET` | `/api/books/{ip_id}/{book_id}` | 书籍详情：章节 + 每章任务状态/音频路径（自动校对磁盘音频与任务状态） |
| `POST` | `/api/books/{ip_id}/{book_id}/enqueue` | 重新/补入队（默认跳过已有音频与排队中任务） |
| `POST` | `/api/books/{ip_id}/{book_id}/retry-failed` | 复查并仅重试确实无音频的失败章节，自动保留 `book_id`/`trace_id` 关联 |
| `POST` | `/api/books/{ip_id}/{book_id}/reparse/preview` | 重新解析预览（不落盘）：默认读取已保存源文件；可 multipart 上传新 `file` 试拆章，返回章节摘要与质量提示 |
| `POST` | `/api/books/{ip_id}/{book_id}/reparse` | 应用重新解析：先备份原书目录，再重建章节结构（正文未变章节保留 `episode_id`/音频/任务）；可上传新源文件、可选 `enqueue=true` 自动补音频；有活动任务返回 `409`，质量阻断时 `enqueue_skipped="quality_blocked"` |
| `GET` | `/api/books/{ip_id}/{book_id}/chapters/{episode_id}` | 读取单章正文（不含 frontmatter），用于书籍管理页微调内容 |
| `PUT` | `/api/books/{ip_id}/{book_id}/chapters/{episode_id}` | 替换单章正文并保留 frontmatter/权利信息（JSON：`content`）；该章有排队/运行中任务时返回 `409` |
| `PATCH` | `/api/books/{ip_id}/{book_id}` | 修改书籍名称、章节名称与章节顺序（JSON：`title` 可选，`chapters[].episode_id` 与 `chapters[].title` 按新顺序传全量；不改变章节 ID/音频关联） |
| `DELETE` | `/api/books/{ip_id}/{book_id}` | 删除整本书：书目录、关联任务记录与仅属于该书的章节导出目录；仍有排队/运行中任务时返回 `409` |
| `POST` | `/api/books/{ip_id}/{book_id}/cover` | 为已导入书籍上传/更换封面（multipart 字段 `file`，PNG/JPG/WebP，默认上限 8MB，`MAX_BOOK_COVER_MB` 可调） |
| `GET` | `/api/books/{ip_id}/{book_id}/cover` | 书籍封面图片（`?download=1` 以 `<书名>-cover.<ext>` 下载，可直接作博客封面） |
| `GET` | `/api/books/{ip_id}/{book_id}/export.zip` | 打包已产出章节音频 + `book.json`（有封面时附带 `cover.*`） |
| `GET` | `/api/audio/export.zip?ip_id=&book_id=&status=` | 批量打包当前筛选范围（IP/书籍/任务状态）已产出的全部音频 zip（含 `manifest.json`）；`ip_id` 可省略表示全部 IP；文件名默认取书籍/文稿标题 |
| `GET` | `/api/audio/merged.mp3?ip_id=&book_id=&status=` | 用 ffmpeg 按顺序把当前筛选范围已产出音频合并成单个 MP3；文件名默认取书籍/文稿标题 |
| `POST` | `/api/uploads` | multipart 上传文稿（.md/.txt 直入；.epub 自动拆章走整本流程），可选入队 |
| `POST` | `/api/compose` | JSON 粘贴文本 → 落盘文稿并异步入队（工厂页口述） |
| `POST` | `/api/preview` | 合成前短片试听（截断正文，默认 edge，返回 mp3，不入队） |
| `POST` | `/api/produce` | **同步**产出一集（CLI / MCP） |
| `POST` | `/api/jobs/produce` | **异步**投递一集 |
| `POST` | `/api/jobs/produce-batch` | 目录/路径列表批量入队（已有音频默认跳过） |
| `GET` | `/api/jobs?status=&ip_id=&book_id=&limit=&offset=` | 任务列表（状态 / IP / 书籍筛选 + 分页 + 状态摘要） |
| `GET` | `/api/jobs/{job_id}` | 查询任务状态 |
| `POST` | `/api/jobs/cleanup` | 清理历史任务记录（`mode`: `finished`/`failed`/`succeeded`）或取消排队任务（`cancel_queued`，不中断合成中任务），可带 `ip_id`/`book_id` 限定范围 |

音频命名：与源文稿 **stem** 相同（如 `ch03-夜雨.mp3`），不再固定 `episode.mp3`。  
打包/合并下载文件名：优先取 `book_id` 对应书名，其次单篇文稿标题（同书多章自动归一到书名），最后回退为 IP id；工厂页会按当前书籍筛选传入 `book_id`。

### 安全与访问控制（P0）

- **鉴权开关**：`API_AUTH_TOKEN` / `API_ADMIN_TOKEN` 任一非空自动开启；`API_AUTH_REQUIRED=1` 且未配令牌时受保护接口返回 503（失败关闭）。`APP_ENV=production` 启动时强制校验：操作令牌 >=16 位且非占位值、`API_AUTH_REQUIRED=1`、`API_AUTH_COOKIE_SECURE=1`、`ENABLE_DOCS=0`，否则进程拒绝启动。`ENABLE_DOCS=0` 关闭 `/docs`、`/redoc`、`/openapi.json`。
- **角色拆分**：配置独立 `API_ADMIN_TOKEN` 后，音色设计/复刻与删除（`DELETE /api/qwen/voices/{id}`）仅管理员可用；普通 `API_AUTH_TOKEN` 为 operator。会话 Cookie 签名含角色，不能提权。
- **限流与预算**：按客户端 + 凭证指纹做进程内 60s 滑窗（默认普通 600/min、昂贵接口 120/min；超限返回 429 + `Retry-After` + `X-RateLimit-*`）。每日 TTS 字符预算持久化在 SQLite（edge 200 万 / qwen/cosyvoice 20 万，0=不限），超预算直接拒绝且任务不重试。
- **请求体与外部响应硬上限**：通用 JSON 2MB、上传总量 +8MB、整本 +2MB；厂商返回音频 / 音色试听文件均有字节上限；Qwen 外部下载仅允许 https 且拒绝内网/环回/保留地址。
- **Worker 可靠性**：默认 `JOB_WORKER_COUNT=4` 并行领取任务（`BEGIN IMMEDIATE` 防双领）；心跳刷新 `updated_at`；超过 `JOB_STALE_RUNNING_SECONDS` 的残留 running **自动重新排队**（不计入 retry）；巡检线程每 `JOB_SWEEP_INTERVAL_SECONDS` 重开瞬时失败、补 pending 章；队列活跃任务超上限返回 429（批量入队跳过 `queue_full`，随后由巡检补队）；优雅停机等待上限 `WORKER_SHUTDOWN_TIMEOUT_SECONDS`；ffmpeg 子进程均有超时；TTS 失败退回当日字符预算。
- **凭证**：脚本用 `X-API-Key` 或 `Authorization: Bearer <token>`；浏览器 `POST /api/auth/login` 后下发 `HttpOnly; SameSite=Lax` 的 HMAC 会话 Cookie（写请求必须带同源 `Origin/Referer`，缺失或跨站返回 403；登录失败按 IP 限速 10 次/5 分钟）。
- **公开接口**：`/api/health`（未登录仅 `status/version`）、`/api/auth/status|login|logout`。
- **路径边界**：`manuscript_path` / `manuscript_dir` 必须落在 `sample-content/`、`UPLOAD_DIR`（或 `MANUSCRIPT_EXTRA_ROOTS`）解析后的真实路径内，拒绝 `..`、绝对路径越界与符号链接逃逸；`ip_id`、`episode_id`、`book_id` 均做严格格式校验。
- **上传/ZIP 限制**：单次上传最多 `MAX_UPLOAD_FILES` 个文件、总大小 ≤ `MAX_UPLOAD_TOTAL_MB`，单文件 ≤ 30 MB；EPUB/DOCX 限制 zip 条目数（5000）、单条解压大小（20 MB）、解压总量（128 MB）与压缩比（>200 倍拒绝）。
- **响应头**：统一加 `X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`、CSP。`traceId` 仍通过 `X-Trace-Id` 与错误体返回。

### Book import（整本导入）

支持 `.txt` / `.md` / `.markdown` / `.epub` / `.docx`，≤ 30 MB（EPUB/DOCX 另有 zip 条目数/解压总量/压缩比限制）。自动拆章规则：

- EPUB：按 OPF spine 文档 + 标题切分（最可靠）
- DOCX：按 `Heading 1..6` 样式切分
- Markdown：按重复出现的标题层级切分
- TXT：按「第X章/回/卷/节/篇」「Chapter N」「序章/前言/楔子/尾声…」等标题行切分；无章节标题则整本作为单章

导入质量校验（`/api/books/split-preview`、`/api/books/import`、`/api/uploads` 与书籍详情/列表均返回 `quality_issues`、`quality_issue_count`、`quality_blocked`）：

| code | 级别 | 触发条件 |
| --- | --- | --- |
| `too_short` | warning | 章节正文 < 120 字（疑似标题页/误拆片段） |
| `too_long` | high | 章节正文 > `max(20000, 全书中位数 × 8)` 字（疑似漏拆或混入索引/附录） |
| `duplicate_title` | high | 归一化标题与前面章节重复 |
| `numbering_inconsistent` | high | 同时存在中文数字/阿拉伯数字「第X章」且数量不一致（指出少数派章节） |
| `single_chapter` | high | 全书仅 1 章且正文 > 20000 字（疑似未识别章节标题） |

每条提示结构：`{index, title, chars, code, severity, message}`（已保存书籍的章节会附带 `episode_id`）。存在 `high` 级别问题时 `quality_blocked=true`：上传/导入即使 `enqueue=true` 也会跳过自动入队并返回 `enqueue_skipped="quality_blocked"`，后台巡检补全 `fill_incomplete_book` 同样跳过；书籍仍会落盘并可在管理页检查/修改章节。用户确认后手动调用 `/api/books/{ip_id}/{book_id}/enqueue`（或前端「生成/补全」操作）会清除该阻断标记并重新按正常流程入队。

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

返回包含 `book_id` / `chapters`（每章 `episode_id`、`status`、`job_id`、`audio_path`）/ `jobs`（`queued`/`running`/`succeeded`/`failed`/`pending`）/ `queued_count` / `skipped_count` / `quality_issue_count` / `quality_blocked` / `enqueue_skipped`（被质量闸门拦截时为 `quality_blocked`）。  
`rights_kind` 仅接受 `original` / `public_domain` / `licensed`；章节文稿落在 `data/uploads/books/<ip>/<book_id>/`，同时保存原始上传文件为 `source.<原后缀>`（`book.json` 记录 `source_file`/`source_size`），供页面内重新解析直接复用。旧版本未保存源文件的书籍在重新解析时需上传原始文档。  
可用 `GET /api/episodes/{ip_id}/{episode_id}/audio` 逐章试听；相同章节重复入队会跳过 `audio_exists` 或 `job_pending`。

页面内重新解析（书籍管理页「重新解析」）：

```bash
# 沿用已保存源文件预览拆章结果（也可追加 -F file=@新版.md 试拆上传文件）
curl -X POST http://127.0.0.1:8091/api/books/demo-reader/<book_id>/reparse/preview

# 应用重新解析并自动为缺失/变更章节入队音频
curl -X POST http://127.0.0.1:8091/api/books/demo-reader/<book_id>/reparse \
  -F file=@修正版.md -F enqueue=true -F ambient=rain
```

- 应用前必须无 `queued`/`running` 任务，否则返回 `409`。
- 应用前整个书目录备份到 `UPLOAD_DIR/reparse-backups/<ip>/<book_id>/<时间戳>/`（含 `book.json`、章节、源文件与封面）。
- 按正文匹配旧章节（同正文优先匹配同标题）：匹配到的章节保留原 `episode_id`、文稿路径、音频与任务记录，仅更新标题/frontmatter 与正文；未匹配的旧章节文稿及任务记录会清理（旧音频导出目录保留不删除，避免误删历史文件）；新增/变更章节生成唯一新 `episode_id`。
- 返回字段：`chapter_count` / `preserved_chapters` / `new_chapters` / `removed_chapters` / `removed_manuscripts` / `removed_jobs` / `backup_dir` / `source_filename` / `source_from_upload` / 质量字段 / `enqueue_skipped` / `queued` / `skipped` / `book`；上传新源文件时同步更新 `source<后缀>` 与书名（未显式传 `title` 且沿用已保存源文件时保留当前自定义书名）。

状态校对：读取书籍详情 / 列表时会核对磁盘音频与任务记录——成功但音频缺失的任务降级为失败；存在音频但任务仍失败的记录自动修复为成功并补上 `audio_path`；遗漏 `book_id` 的历史任务自动补关联。`retry-failed` 只入队校对后仍失败的章节：

```bash
curl -X POST http://127.0.0.1:8091/api/books/demo-reader/<book_id>/retry-failed \
  -H 'Content-Type: application/json' -d '{"tts_provider":"edge"}'
# 返回 failed_detected / reconciled{relinked_jobs,repaired_jobs,demoted_jobs} / queued / book
```

### Bulk download / merge（批量下载与合并单文件）

不用逐集点「下载」：按 `ip_id`、`book_id`、`status` 筛选范围一次性取走已产出的音频；三个参数可任意组合，`ip_id` 省略表示全部 IP。

```bash
# 打包当前 IP 全部已产出音频（zip 内含音频 + manifest.json）
curl -OJ "http://127.0.0.1:8091/api/audio/export.zip?ip_id=demo-reader"

# 只打包某本书（按章节顺序）
curl -OJ "http://127.0.0.1:8091/api/audio/export.zip?ip_id=demo-reader&book_id=<book_id>"

# 只打包状态为已完成（succeeded）的音频；failed/queued 等没有音频的状态会返回 404
curl -OJ "http://127.0.0.1:8091/api/audio/export.zip?ip_id=demo-reader&status=succeeded"

# 合并为单个 MP3（需要本机 ffmpeg）
curl -OJ "http://127.0.0.1:8091/api/audio/merged.mp3?ip_id=demo-reader&book_id=<book_id>"
```

- 筛选参数与 `/api/jobs` 一致：`status` 支持 `queued|running|succeeded|failed`，非法状态返回 **400**；`book_id` 指定书籍；`ip_id` 省略时跨全部 IP 汇总。
- 书籍维度按 `book.json` 章节顺序输出；IP 维度按节目创建时间/`episode_id` 排序。
- zip 里音频文件名与源文稿 stem 一致，重名时自动加 `episode_id` 前缀；`manifest.json` 记录筛选条件（`ip_id` / `book_id` / `status`）及每集 `episode_id` / `title` / `file` / `bytes`。
- 合并走 ffmpeg concat filter，统一重采样为 44.1kHz 立体声 MP3（128kbps），章节头尾直接衔接。
- 当前筛选范围没有任何已产出音频 → **404**（不会回退成全部音频）；本机缺少 ffmpeg 合并时 → **400**。
- 工厂页「最近任务」的「打包下载全部音频」「合并为单个 MP3」与任务管理页的「打包下载当前筛选」「合并当前筛选」都严格作用于当前的状态/书籍/IP 筛选范围，并默认以书籍或文稿名称命名文件。

### Ambient（环境白噪音）

默认给新合成音频叠加极轻的程序合成环境音（非第三方录音，无版权素材），保证朗读人声始终为主：

- `ambient` 可选 `rain`（细雨，默认）/ `heavy_rain`（大雨）/ `wind`（微风）/ `ocean`（海浪）/ `stream`（溪流）/ `fire`（篝火）/ `white`（白噪音）/ `off`（关闭）；均由 ffmpeg 程序合成、无第三方录音；支持 `POST /api/compose`、`/api/preview`、`/api/jobs/produce`、`/api/jobs/produce-batch`、整本导入/上传（form 字段）与书籍入队/重试接口。非法值返回 **400**。
- 混音经 ffmpeg `anoisesrc` + 低通/高通程序生成，各音源先做响度校准；音量默认 `0.06`（硬上限 `0.12`），并经过轻度 sidechaincompress 旁链闪避：人声响起时环境音略压低，但不会被压没，停顿处可听到底噪且不抢人声。
- 环境音仅在 ffmpeg/混音成功时叠加；失败会自动保留纯人声，不阻断合成。可用 `TTS_AMBIENT_ENABLED=false` 整体关闭。
- 验证是否生效：导出目录同时保留纯人声 `raw.mp3` 与终稿 `<章节>.mp3`；对含停顿的片段分别跑 `ffmpeg -ss <起点> -t <时长> -i <文件> -af volumedetect -f null -`，终稿在停顿段的 `mean_volume` 应明显高于 `raw.mp3`（新混音默认约 -32dB，旧逻辑约 -51dB）。

### Compose（粘贴文本）

```json
POST /api/compose
{
  "ip_id": "demo-reader",
  "text": "雨停之后，巷口又响起卖豆浆的吆喝。",
  "reading_style": "gentle_girl",
  "ambient": "rain"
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
  "reading_style": "gentle_girl",
  "ambient": "rain"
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

可选 `voice_id` / `reading_style`（取值见 `GET /api/health` 的 `voice_choices` / `reading_presets`；空则用 IP YAML 默认）。  
成功时 `status` 恒为 `produced`。长文会阻塞 HTTP；Web 试听台请用异步 jobs。

### Produce job（异步）

```json
POST /api/jobs/produce
{
  "ip_id": "demo-reader",
  "manuscript_path": "sample-content/ep01-gongban-duanwen.md",
  "reading_style": "warm_friend"
}

→ { "job_id": "…", "status": "queued", "trace_id": "…" }

GET /api/jobs/{job_id}
→ status: queued | running | succeeded | failed
```

进程内多 worker 并行执行（`JOB_WORKER_COUNT`，health 返回 `workers` / `worker_target`）；成功时含 `episode_id` / `audio_path`；失败时含 `error`。  
`book_id` 可选（重试章节时保留书籍关联；缺省会按文稿路径/历史任务自动推断）。  
失败自动重试：最多重试 **3** 次（`JOB_MAX_RETRIES`），每次指数退避 + 区间随机抖动（默认 `JOB_RETRY_BASE_SECONDS=15`、`JOB_RETRY_MAX_SECONDS=300`，即约 15–30s / 30–60s / 60–120s），期间任务回到 `queued` 并带 `retry_count` / `next_retry_at` / 上次 `error`；超过 3 次仍失败才最终置为 `failed`。  
`GET /api/health` 的 `jobs` 为各状态计数；`voice_choices` 为可选音色（中文标签），`reading_presets` 为工厂页可选朗读风格。

### Task management（任务管理页）

页面入口：工厂页右上角「任务管理 →」或直接访问 `GET /tasks`。展示全部 IP 的任务，支持：

- 摘要卡片：全部 / 排队中 / 重试中 / 合成中 / 已完成 / 失败；
- 筛选：IP、状态、书籍、每页条数；分页（20 / 50 / 100 条/页）；
- 任务卡片基础信息：任务 ID、`trace_id`、IP、书籍、TTS 引擎/音色/风格、重试进度与下次重试时间、创建/开始/结束/更新时间、文稿/音频路径、错误信息；
- 操作：成功任务试听/下载/打包，失败任务「重新入队」（保留 `book_id` 与生成参数）。

对应接口 `GET /api/jobs` 返回 `jobs` 列表及分页/摘要字段：`total`（当前筛选总数）、`offset`、`limit`、`summary`（`queued` / `running` / `succeeded` / `failed` / `retrying` / `total`，其中摘要按 IP/书籍范围统计、不受 `status` 筛选影响）。

### TraceId（全链路排查）

所有 HTTP 请求都会分配 traceId：优先沿用请求头 `X-Trace-Id`（或 `X-Request-Id`），否则自动生成；响应头统一返回 `X-Trace-Id`，错误 JSON 附带 `trace_id`，日志格式包含 `[trace=…]`。入队任务会保存创建请求的 `trace_id`，后台合成/重试日志沿用同一 traceId，可在 `GET /api/jobs/{job_id}` 中查看。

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
