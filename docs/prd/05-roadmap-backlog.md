# 05 · 路线图与 Backlog

对齐 [`../tech/KB_INTEGRATION.md`](../tech/KB_INTEGRATION.md)。

| 阶段 | 主题 | 状态 |
|------|------|------|
| P0 | CLI + 基础 produce API + 整合文档 | ✅ |
| **P1** | Episode 状态、详情、音频流、权利预检、CLI 对齐 | ✅ |
| **P2** | 独立 MCP `vip_*`；KB ingest / 只读 Tool / embed | ✅ |
| **P3** | KB Web 试听台 + 受控 produce/status | ✅ |
| **P4** | TTS 异步 job + health 计数（存储可插拔仍 backlog） | ✅ 最小切片 |
| **P5** | 多渠道清单 + platform_url 校验（半自动仍不做） | ✅ 最小切片 |

## Backlog

| 优先级 | 项 | 说明 |
|--------|-----|------|
| P3 | 气口/喘气采样混音 | ✅ PROSODY T1（自有合成 breath + ffmpeg amix） |
| P3 | IP 韵律预设 + 段级微起伏 | ✅ PROSODY T3/T4（edge；真情感 style 仍要 T2） |
| P4 | 存储可插拔（S3 等） | 本切片不做 |
| P4 | CosyVoice HTTP provider | ✅ 0.8.0（sidecar + 自有 ref + fallback edge） |
| P4 | Azure/SSML 可选引擎 | PROSODY T2 余项（`mstts:express-as` 等） |
| P5 | 多 platform_url / 分渠道回写 | 当前单链接；仍人工上传 |
