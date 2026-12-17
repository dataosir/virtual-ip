# F02 · 权利与 AI 标识

## 1. 目标

默认合规：仅允许 `original` / `public_domain` / `licensed`；强制 AI 显式口播标识。

## 2. 范围

**In**：`rights_check`、`labeling`、meta.compliance、上传清单禁忌。  
**Out**：法律意见书；平台代审。

## 3. 规则摘要

| kind | 要求 |
|------|------|
| `unauthorized` / `unknown` | 拒绝 |
| `public_domain` | 必填 `source` |
| `licensed` | `license_ref` 或 `source` |
| `original` | 建议填 `source` |

只读预检：`rights-check` / `POST /api/rights/check`。

## 4. 验收

- [x] ep00 unauthorized 拦截  
- [x] 口播前缀含 AI 披露  
- [x] API 预检返回 ok/reason
