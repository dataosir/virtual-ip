# virtual-ip 架构

对齐参考：`../enterprise-kb-py` 的分层习惯（config / models / services / store / API），但范围收束为 **内容产出管线**，不是 RAG。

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
  labeling（开场 AI 口播）
        │
        ▼
  TTS（edge-tts | mock）
        │
        ▼
  export 包（mp3/wav + meta.json + netease-upload.md）
        │
        ▼
  episode_store（SQLite 元数据）
```

## 目录

```
app/
  main.py                 # FastAPI：health / produce
  cli.py                  # python -m app.cli produce
  config.py
  models/                 # domain + pydantic schemas
  services/
    ip_loader.py
    manuscript_loader.py
    rights_check.py
    labeling.py
    tts.py
    export.py
    pipeline.py           # 编排入口（≈ RagEngine）
  store/
    episode_store.py
ips/                      # IP 圣经
sample-content/           # 样例文稿
data/exports/             # 产出
```

## 非目标（v0.1）

- 自动登录网易云上传
- 唱歌轨 / 音乐生成
- 克隆他人声线
- 多租户 / 鉴权 SaaS
