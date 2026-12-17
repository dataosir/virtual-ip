"""virtual-ip MCP Server（stdio）。"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from app.mcp import handlers as h

mcp = MCPServer(
    "virtual-ip",
    instructions=(
        "virtual-ip MCP：只读列表/权利/清单；"
        "写操作 vip_produce / vip_mark_status 必须 confirm=true。"
    ),
)


@mcp.tool(description="检查 virtual-ip 版本与 TTS provider。")
def vip_health() -> str:
    return h.vip_health_json()


@mcp.tool(description="列出可用的 vip_* MCP 工具说明。")
def vip_tools_catalog() -> str:
    return h.vip_tools_catalog_json()


@mcp.tool(description="列出 ips/*.yaml 中的 IP id。")
def vip_list_ips() -> str:
    return h.vip_list_ips_json()


@mcp.tool(description="列出已产出节目；可选按 ip_id、status 过滤。")
def vip_list_episodes(ip_id: str = "", status: str = "") -> str:
    return h.vip_list_episodes_json(ip_id=ip_id or None, status=status or None)


@mcp.tool(description="查看单集详情（路径、权利、状态）。")
def vip_get_episode(ip_id: str, episode_id: str) -> str:
    return h.vip_get_episode_json(ip_id, episode_id)


@mcp.tool(description="只读预检文稿权利，不调用 TTS。manuscript_path 可为相对仓库根路径。")
def vip_rights_check(manuscript_path: str) -> str:
    return h.vip_rights_check_json(manuscript_path)


@mcp.tool(description="读取网易云上传清单 Markdown。")
def vip_get_upload_guide(ip_id: str, episode_id: str) -> str:
    return h.vip_get_upload_guide_json(ip_id, episode_id)


@mcp.tool(description="受控产出一集。必须 confirm=true。")
def vip_produce(
    ip_id: str,
    manuscript_path: str,
    confirm: bool = False,
    tts_provider: str = "",
) -> str:
    return h.vip_produce_json(
        ip_id,
        manuscript_path,
        confirm=confirm,
        tts_provider=tts_provider or None,
    )


@mcp.tool(description="受控迁移状态。必须 confirm=true；uploaded 需 platform_url。")
def vip_mark_status(
    ip_id: str,
    episode_id: str,
    status: str,
    confirm: bool = False,
    platform_url: str = "",
) -> str:
    return h.vip_mark_status_json(
        ip_id,
        episode_id,
        status,
        confirm=confirm,
        platform_url=platform_url or None,
    )
