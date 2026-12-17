# virtual-ip × enterprise-kb 整合规划

> **状态**：规划推进中 — **P0–P4 最小切片已落地**（异步 `POST /api/jobs/produce` + 试听台轮询）。存储可插拔 / P5 未做。  
> **对齐参考**：`../enterprise-kb-py/docs/enterprise/TEA_INTEGRATION.md`。  
> **KB 侧镜像入口**：`../enterprise-kb-py/docs/enterprise/VIP_INTEGRATION.md`。

---

## 1. 目标

把原创虚拟 IP **读书管线**做成可生产运营的闭环，并可选接入企业知识库作为「控制室」：

1. **工厂**：`virtual-ip` 继续独立 — 权利校验 → AI 口播标识 → TTS → 导出包。  
2. **控制室**：`enterprise-kb-py` — 试听、素材管理、上传清单、人设/文稿 RAG、对话框/`vip_*` Tool。  
3. **分发**：网易云等平台以 **人工上传 + 状态回写** 为主；不把爬虫登录当生产依赖。

| 系统 | 定位 | 对外接口（规划） |
|------|------|------------------|
| **virtual-ip** | 内容产出真相源 | CLI、HTTP API、独立 MCP `vip_*` |
| **enterprise-kb-py** | 编排 / 检索 / 试听 UI | HTTP `:8081`、KB MCP；经适配层调 VIP |

---

## 2. 硬约束

1. **不 merge 代码库** — 产出逻辑只在 `virtual-ip`；KB 通过 HTTP / 子进程 CLI / MCP 调用。  
2. **KB 不复制** TTS、权利规则、口播标识实现。  
3. **写操作默认受控** — `produce`、删素材需确认 + 审计；MCP/对话默认先只读。  
4. **网易云上传默认人工** — 工具保证包与清单质量；自动上架仅在有官方/合作 API 时另议。  
5. **合规默认** — 合成原创音色 + 自有/公版/已授权文本 + 显式 AI 标识；`unauthorized` 永不进入「可上传」。  
6. **失败降级** — VIP 不可达时，KB 仍可答已入库人设/历史稿；试听与 produce 明确报错。

---

## 3. 总体架构

```text
文稿 MD + IP YAML
        │
        ▼
┌───────────────────┐
│  virtual-ip       │  权利 → 标识 → TTS → 导出包 + episode 状态
│  CLI / HTTP / MCP │
└─────────┬─────────┘
          │
    ┌─────┼──────────────┐
    ▼     ▼              ▼
  API   vip_* MCP    data/exports/ + 对象存储
    │     │              │
    └─────┴──────► enterprise-kb
                      │
         ┌────────────┼────────────┐
         ▼            ▼            ▼
    Web 试听台    RAG 人设/稿    Chat vip_* Tool
         │
         ▼
    人工上传网易云 → 回写 uploaded + URL
```

**三条链路**

| 链路 | 触发 | 数据 / 能力 |
|------|------|-------------|
| **A · 知识入库** | 手动 / cron | IP 圣经、文稿、口播稿、上传指南 → RAG |
| **B · Tool 调用** | 对话框 / MCP 客户端 | 实时 `vip_*`（列表、权利检查、受控 produce） |
| **C · 试听与素材台** | Web UI | 音频流、选集、清单勾选、状态机 |

---

## 4. 交互形态结论（为何不学 tea 菜单）

| | tea | enterprise-kb | virtual-ip |
|---|---|---|---|
| 主入口 | 数字菜单 + 日循环录入 | Web + API；CLI 做批处理 | **一发 CLI / API** 为主 |
| 人机节奏 | 高频决策与账本 | 探索式问答与调参 | 批处理产出 + 站外上传 |

本工程 **不上 tea 式交互菜单**。生产级体验走 **enterprise-kb Web**（试听、管理）；Agent 协作走 **MCP**；跑批走 **HTTP/CLI**。

---

## 5. 领域与状态（virtual-ip 扩展）

### 5.1 Episode 状态机（规划）

```text
draft → produced → previewed → ready_to_upload → uploaded
                 ↘ rejected（权利/试听不过）
```

| 状态 | 含义 |
|------|------|
| `draft` | 仅有文稿，未合成 |
| `produced` | 已出导出包 |
| `previewed` | 至少完成一次试听确认（人工或 Web 标记） |
| `ready_to_upload` | 权利 OK + 试听通过 + 清单检查通过 |
| `uploaded` | 已回写平台 URL / 上架时间 |
| `rejected` | 不可上架（须改稿或换权利） |

### 5.2 素材对象（规划）

每集导出目录保持现有约定，并索引到 store：

| 资产 | 文件 / 字段 |
|------|-------------|
| 音频 | `episode.mp3`（或 wav） |
| 元数据 | `meta.json` |
| 口播全文 | `spoken-script.txt` |
| 上传清单 | `netease-upload.md` |
| 可选封面 | `cover.png`（自有视觉） |
| 运行态 | `status`、`duration_sec`、`voice_id`、`platform_urls[]` |

---

## 6. HTTP 契约（生产主契约）

> CLI / MCP 字段与 HTTP **同构**；CLI 只做薄壳。

| 方法 | 路径 | 说明 | 分期 |
|------|------|------|------|
| `GET` | `/api/health` | 健康 | ✅ P0 |
| `GET` | `/api/ips` | IP 列表 | ✅ P0 |
| `POST` | `/api/produce` | 同步产出 | ✅ P0 |
| `POST` | `/api/jobs/produce` | 异步投递 | ✅ P4 |
| `GET` | `/api/jobs/{job_id}` | 任务状态 | ✅ P4 |
| `GET` | `/api/episodes` | 列表；`ip_id` / `status` 过滤 | ✅ P1 |
| `GET` | `/api/episodes/{ip_id}/{episode_id}` | 详情 | ✅ P1 |
| `GET` | `/api/episodes/{ip_id}/{episode_id}/audio` | 音频流 | ✅ P1 |
| `PATCH` | `/api/episodes/{ip_id}/{episode_id}/status` | 状态迁移 | ✅ P1 |
| `POST` | `/api/rights/check` | 权利预检 | ✅ P1 |
| `GET` | `/api/episodes/{…}/upload-guide` | 上传清单 | ✅ P1 |
| `GET` | `/api/statuses` | 状态目录与迁移表 | ✅ P1 |

配置约定（规划）：

```bash
VIP_HOME=/path/to/virtual-ip
VIP_API_BASE_URL=http://127.0.0.1:8091
VIP_KB_TENANT=virtual-ip
VIP_TRANSPORT=http   # http | subprocess | mcp
```

---

## 7. MCP `vip_*`（对齐 tea 双 Server 模式）

### 7.1 Tool 分级

**Phase 1 — 只读**

| Tool | 说明 |
|------|------|
| `vip_health` | 健康与 TTS provider |
| `vip_list_ips` | IP 列表 |
| `vip_list_episodes` | 按 IP / status 过滤 |
| `vip_get_episode` | 单集 meta + 路径摘要 |
| `vip_rights_check` | 文稿权利预检 |
| `vip_get_upload_guide` | 上传清单文本 |

**Phase 2 — 受控写**

| Tool | 门禁 |
|------|------|
| `vip_produce` | 显式确认；审计；可选仅 admin |
| `vip_mark_status` | 限制允许的迁移边；`uploaded` 需 URL |

### 7.2 部署

| 方式 | 说明 |
|------|------|
| 独立 Server | `virtual-ip/scripts/mcp_vip_server.py`（规划） |
| 嵌入 KB | `KB_MCP_EMBED_VIP=true` 时注册同名 `vip_*`（与 TEA 的 embed 开关同构） |
| 推荐内网 | 双 Server：`enterprise-kb` + `virtual-ip`；KB MCP 仅 `kb_*` |

stdio MCP **不替代** HTTP：生产跑批、Web 试听必须走 API。

---

## 8. 进知识库的三条链路（摘要）

细节以 KB 侧 [`VIP_INTEGRATION.md`](../../../enterprise-kb-py/docs/enterprise/VIP_INTEGRATION.md) 为准。

### 8.1 链路 A · 入库范围

| 路径（相对 VIP_HOME） | doc_type | 策略 |
|----------------------|----------|------|
| `ips/*.yaml` | `ip_bible` | 变更时 re-ingest |
| `sample-content/**/*.md`、成稿目录 | `manuscript` | 按 episode 一条 |
| `data/exports/**/spoken-script.txt` | `spoken_script` | produce 后 |
| `data/exports/**/netease-upload.md` | `upload_guide` | produce 后 |
| **排除** | — | 原始音频二进制不进向量；仅元数据 / 文本 |

元数据建议：`tenant_id=virtual-ip`（或按 IP）、`source=virtual-ip`、`ip_id`、`episode_id`、`rights_kind`。

### 8.2 链路 B · 适配层（KB）

```text
app/integrations/vip/
  config.py / transport.py / http_transport.py
  subprocess_transport.py / tools.py / sanitize.py
```

- **优先 HTTP**（`VIP_API_BASE_URL`）  
- 兜底：`python -m app.cli …`（`VIP_HOME`）  
- 可选：短连接 MCP

### 8.3 链路 C · Web

- 侧栏或独立页「读书 IP」：选集、`<audio>` 试听、权利徽章、清单勾选、打开导出目录  
- 不在 v0.1 做；依赖 VIP P1 音频流 API

---

## 9. 实施分期

| 阶段 | 侧 | 交付 | 验收 |
|------|----|------|------|
| **P0** | VIP | CLI + produce API；整合文档 | ✅ `make produce` / `POST /api/produce` |
| **P1** | VIP | Episode 状态、详情、音频流、权利预检、CLI `list/show/status/rights-check` | ✅ pytest + `GET …/audio` / `PATCH …/status`；见 [`API.md`](API.md) |
| **P2** | VIP + KB | 独立 `vip_*` MCP；KB ingest 文稿/人设；只读 Tool / embed | ✅ 见 [`MCP.md`](MCP.md)；KB `jobs/vip_ingest` + `KB_MCP_EMBED_VIP` |
| **P3** | KB | Web 试听台 + 清单勾选 + 受控 produce/status | ✅ `vip-studio.html`；MCP/API `confirm=true` |
| **P4** | VIP | TTS 异步 job + health `jobs` 计数；KB 试听台轮询 | ✅ 进程内 worker；存储可插拔仍 backlog |
| **P5** | 分发 | 多渠道清单 + URL 校验；半自动仅在有官方 API 时 | ✅ `upload-guide.md`（网易云/小宇宙）；`platform_url` 须 http(s)；半自动不做 |

---

## 10. 生产级读书闭环（目标 SOP）

1. 准备文稿（front matter 含 `rights`）与 IP 圣经。  
2. `produce`（CLI/API/受控 Tool）。  
3. Web **试听** → 通过则 `previewed` / `ready_to_upload`，否则改稿重出。  
4. 按 `netease-upload.md` **人工**上架网易云（分类、简介含 AI 标识、自有封面）。  
5. 回写 `uploaded` + 节目 URL。  
6. 人设与历史口播进 KB，供运营问答与合规追溯。

---

## 11. 非目标（明确不做或长期不做）

- tea 式数字菜单 / 终端交互向导作为主 UX  
- 自动登录网易云创作者中心上传（无官方 API 前）  
- 克隆他人/明星声线  
- 未授权网文朗读  
- 将 VIP 业务逻辑 merge 进 enterprise-kb 仓库  

---

## 12. 文档与代码锚点

| 位置 | 职责 |
|------|------|
| 本文 | VIP 侧整合与分期权威稿 |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 当前管线架构 |
| KB `docs/enterprise/VIP_INTEGRATION.md` | KB 适配、入库、Web、安全 |
| KB `docs/prd/05-roadmap-backlog.md` | VIP 整合 backlog 条目 |
| `app/cli.py` / `app/main.py` / `app/services/pipeline.py` | 现有实现入口 |

变更契约时：先改本文与 KB 镜像文档，再改代码。
