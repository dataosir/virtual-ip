# virtual-ip 架构

对齐参考：`../enterprise-kb-py` 的分层习惯（config / models / services / store / API），范围收束为 **内容产出管线**，不是 RAG。

当前版本：**0.3.0（P2 MCP 只读 + KB 入库对接）**。

## 定位

Idea 12（indie-build-log）：原创虚拟 IP，**先读书、后唱歌**；合规默认「合成原创音色 + 自有/公版文本 + AI 标识」；导出包供手工上传网易云播客。

## 数据流

```
IP YAML (ips/)
   + 文稿 Markdown（front matter: rights）
        │
        ▼
  rights_check ──FAIL→ 拒绝（不调 TTS）
        │ OK
        ▼
  labeling（开场 AI 口播 + 韵律 [pause:N]）
        │
        ▼
  TTS（可插拔：edge | cosyvoice HTTP | mock；切段停顿+气口）
        │
        ▼
  export 包（音频 + meta.json + upload-guide.md + status.json）
        │
        ▼
  episode_store（SQLite：含 status / platform_url）
```

状态迁移（试听 / 可上传 / 已上架）经 `status` 服务与 `PATCH /api/episodes/.../status`，不重新走 TTS。  
TTS 插件见 [`TTS_PROVIDERS.md`](TTS_PROVIDERS.md)；韵律见 [`PROSODY.md`](PROSODY.md)。

## 目录

```
app/
  main.py                 # FastAPI
  cli.py                  # produce / list / show / rights-check / status
  mcp/                    # stdio MCP vip_*
  config.py
  models/                 # domain + pydantic schemas
  services/
    ip_loader.py
    manuscript_loader.py
    rights_check.py
    labeling.py
    prosody.py            # 停顿标记 enrich/parse
    expressiveness.py     # 朗读预设 + instruct
    tts.py                # 编排：切段/气口/降级
    tts_providers/        # edge | cosyvoice | mock
    export.py
    status.py
    pipeline.py
  store/
    episode_store.py
scripts/mcp_vip_server.py
ips/
assets/voices/            # CosyVoice 自有参考干声
sample-content/
data/exports/
docs/
```

## 非目标（当前）

- 自动登录网易云上传
- 唱歌轨 / 音乐生成
- 克隆他人声线（`clone_other` 禁用；CosyVoice 仅自有/授权参考干声）
- 在 VIP 进程内嵌 torch / CosyVoice 权重
- tea 式终端数字菜单
- 多租户 / 鉴权 SaaS

## 后续整合

与 `enterprise-kb-py` 的 MCP / 试听台整合见 [`KB_INTEGRATION.md`](KB_INTEGRATION.md)。  
HTTP 契约见 [`API.md`](API.md)。
