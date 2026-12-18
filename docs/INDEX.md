# 文档总索引

> 增删改 `docs/` 内 `.md` 时须同步更新本文件。

## 根

| 文件 | 职责 |
|------|------|
| [`README.md`](README.md) | 文档中心入口 |
| [`INDEX.md`](INDEX.md) | 本清单 |

## 使用指南 `guides/`

| 文件 | 职责 |
|------|------|
| [`guides/README.md`](guides/README.md) | 指南层导读 |
| [`guides/GETTING_STARTED.md`](guides/GETTING_STARTED.md) | **3 分钟上手（业务向）** |
| [`guides/SIMPLE_START.md`](guides/SIMPLE_START.md) | 双击一键启动（无需 Docker） |
| [`guides/DOCKER.md`](guides/DOCKER.md) | Docker 一键跑 / 分发给同事 |

## 产品 `prd/`

| 文件 | 职责 |
|------|------|
| [`prd/README.md`](prd/README.md) | PRD 导读与功能索引 |
| [`prd/00-product-overview.md`](prd/00-product-overview.md) | 定位 / 非目标 / 成功度量 |
| [`prd/01-domain-model.md`](prd/01-domain-model.md) | IP、文稿、Episode、状态机 |
| [`prd/02-user-workflow.md`](prd/02-user-workflow.md) | 产出 → 试听 → 上传 SOP |
| [`prd/03-features/F01-produce-pipeline.md`](prd/03-features/F01-produce-pipeline.md) | 产出管线 |
| [`prd/03-features/F02-rights-compliance.md`](prd/03-features/F02-rights-compliance.md) | 权利与 AI 标识 |
| [`prd/03-features/F03-episode-assets.md`](prd/03-features/F03-episode-assets.md) | 素材管理与状态 API（P1） |
| [`prd/03-features/F04-export-netease.md`](prd/03-features/F04-export-netease.md) | 导出包与网易云清单 |
| [`prd/03-features/F05-mcp-readonly.md`](prd/03-features/F05-mcp-readonly.md) | MCP 只读 vip_*（P2） |
| [`prd/03-features/F06-kb-studio.md`](prd/03-features/F06-kb-studio.md) | KB 试听台与受控写（P3） |
| [`prd/05-roadmap-backlog.md`](prd/05-roadmap-backlog.md) | 分期与 backlog |

## 技术 `tech/`

| 文件 | 职责 |
|------|------|
| [`tech/README.md`](tech/README.md) | 技术层导读 |
| [`tech/ARCHITECTURE.md`](tech/ARCHITECTURE.md) | 架构与目录 |
| [`tech/API.md`](tech/API.md) | HTTP / CLI 契约 |
| [`tech/MCP.md`](tech/MCP.md) | stdio MCP `vip_*`（P2 只读） |
| [`tech/PROSODY.md`](tech/PROSODY.md) | 停顿 / 拟真人与 TODO |
| [`tech/TTS_PROVIDERS.md`](tech/TTS_PROVIDERS.md) | 可插拔 TTS（edge / CosyVoice sidecar） |
| [`tech/KB_INTEGRATION.md`](tech/KB_INTEGRATION.md) | × enterprise-kb 整合规划 |
| [`tech/LOGIN_CENTER_PLAN.md`](tech/LOGIN_CENTER_PLAN.md) | 统一登录中心 / 心跳防刷规划 |
| [`tech/AUDIO_BILLING_PLAN.md`](tech/AUDIO_BILLING_PLAN.md) | 音频合成计费规划 |
