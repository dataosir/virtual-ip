# F03 · 素材与状态管理（P1）

## 1. 目标

节目可列表、可详情、可拉音频试听、可迁移状态并回写平台 URL；为 KB 试听台与 MCP 提供 HTTP 契约。

## 2. 范围

**In**

- Episode 状态机与 `status.json` sidecar  
- `GET /api/episodes` 过滤  
- `GET …/audio`、`…/upload-guide`  
- `PATCH …/status`  
- CLI：`list` / `show` / `status`  

**Out**

- Web 播放器（KB P3）  
- 对象存储（P4）  
- MCP `vip_*`（P2）

## 3. 代码锚点

| 模块 | 职责 |
|------|------|
| `app/services/status.py` | 迁移规则 |
| `app/store/episode_store.py` | SQLite + sidecar |
| `app/main.py` | HTTP |
| `app/cli.py` | 子命令 |

## 4. 验收

- [x] produced→previewed→ready_to_upload→uploaded（含 URL）  
- [x] 非法跳跃 400  
- [x] 音频流 200  
- [x] pytest：`test_status` / `test_episode_store` / `test_api`
