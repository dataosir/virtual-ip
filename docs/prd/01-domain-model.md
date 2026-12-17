# 01 · 领域模型

## 1. IpProfile（IP 圣经）

来源：`ips/<id>.yaml`

| 字段 | 说明 |
|------|------|
| `id` / `display_name` | 标识与展示名 |
| `persona` | 人设文案 |
| `voice_scheme` | `synthetic_original`（默认）/ `clone_self`；`clone_other` 禁用 |
| `voice_id` | TTS 音色 |
| `disclosure_line` | 覆盖默认 AI 口播标识 |
| `taboos` | 禁忌列表（写入上传清单） |

## 2. Manuscript（文稿）

Markdown + YAML front matter。

| 字段 | 说明 |
|------|------|
| `episode_id` / `title` | 集标识与标题 |
| `category_hint` | 网易云分类建议 |
| `rights.kind` | `original` / `public_domain` / `licensed` / `unauthorized` / `unknown` |
| `rights.source` / `license_ref` / `note` | 依据 |

## 3. EpisodePackage / Episode 记录

产出后的一集：导出目录 + SQLite 行 + 可选 `status.json` sidecar。

## 4. 状态机

```text
draft → produced → previewed → ready_to_upload → uploaded
                 ↘ rejected
```

| 状态 | 含义 |
|------|------|
| `draft` | 仅文稿（未入库；预留） |
| `produced` | 已合成导出包；`produce` 落库恒为该状态 |
| `previewed` | 试听确认 |
| `ready_to_upload` | 可按清单上传 |
| `uploaded` | 已回写 `platform_url` |
| `rejected` | 不可上架 |

合法边见 `app/services/status.py` 的 `ALLOWED_TRANSITIONS`；`uploaded` **必须**带平台 URL。  
重新 `produce` 同一集：状态重置为 `produced`，清空 `platform_url`。
