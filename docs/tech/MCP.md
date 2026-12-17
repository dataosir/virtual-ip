# MCP Server（stdio）— virtual-ip

> 将读书管线 **只读** 能力暴露为 MCP Tools，供 Cursor / goose 等客户端调用。与 FastAPI `:8091` **并行**：共用 `data/` 与 store。

## 架构

```
MCP 客户端 ──stdio──► app/mcp/server.py ──► store / rights_check（进程内）
浏览器/脚本 ──HTTP──► app/main.py         ──► 同上
```

## 安装

```bash
make install-mcp
# 或: .venv/bin/pip install -r requirements-mcp.txt
```

## Tools（P2 只读）

| Tool | 说明 | HTTP 等价 |
|------|------|-----------|
| `vip_health` | 版本 / TTS | `GET /api/health` |
| `vip_tools_catalog` | 工具与状态机目录 | `GET /api/statuses`（部分） |
| `vip_list_ips` | IP 列表 | `GET /api/ips` |
| `vip_list_episodes` | 节目列表 | `GET /api/episodes` |
| `vip_get_episode` | 详情 | `GET /api/episodes/{ip}/{ep}` |
| `vip_rights_check` | 权利预检 | `POST /api/rights/check` |
| `vip_get_upload_guide` | 上传清单 | `GET …/upload-guide` |

**受控写（P3）**：`vip_produce` / `vip_mark_status` — **必须** `confirm=true`。

## Cursor 配置示例

```json
{
  "mcpServers": {
    "virtual-ip": {
      "command": "/Users/you/virtual-ip/.venv/bin/python",
      "args": ["/Users/you/virtual-ip/scripts/mcp_vip_server.py"],
      "env": {
        "PYTHONPATH": "/Users/you/virtual-ip"
      }
    }
  }
}
```

与 enterprise-kb 双 Server：KB 设 `KB_MCP_EMBED_VIP=false` 时只挂 `kb_*`，本 Server 提供 `vip_*`。

## 测试

```bash
make test   # tests/test_mcp_tools.py 不依赖 mcp 包
```
