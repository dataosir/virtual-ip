# F05 · MCP 只读工具（P2）

## 1. 目标

向 Agent 暴露与 HTTP 同构的只读 `vip_*` Tools；**不**暴露 produce / 状态写。

## 2. 范围

**In**：独立 Server `scripts/mcp_vip_server.py`；工具见 [`../../tech/MCP.md`](../../tech/MCP.md)。  
**Out**：写操作；KB Web 试听（P3）。

## 3. 验收

- [x] `execute_vip_tool` 单测不依赖 mcp 包  
- [x] 可 `make install-mcp` 后由 Cursor 拉起  
- [x] KB 可 `KB_MCP_EMBED_VIP` 内嵌同名工具（经 HTTP）
