from __future__ import annotations

from app.mcp.tools import tool_result_json


def vip_health_json() -> str:
    return tool_result_json("vip_health")


def vip_tools_catalog_json() -> str:
    return tool_result_json("vip_tools_catalog")


def vip_list_ips_json() -> str:
    return tool_result_json("vip_list_ips")


def vip_list_episodes_json(
    ip_id: str | None = None, status: str | None = None
) -> str:
    return tool_result_json(
        "vip_list_episodes",
        ip_id=ip_id or None,
        status=status or None,
    )


def vip_get_episode_json(ip_id: str, episode_id: str) -> str:
    return tool_result_json("vip_get_episode", ip_id=ip_id, episode_id=episode_id)


def vip_rights_check_json(manuscript_path: str) -> str:
    return tool_result_json("vip_rights_check", manuscript_path=manuscript_path)


def vip_get_upload_guide_json(ip_id: str, episode_id: str) -> str:
    return tool_result_json(
        "vip_get_upload_guide", ip_id=ip_id, episode_id=episode_id
    )


def vip_produce_json(
    ip_id: str,
    manuscript_path: str,
    *,
    confirm: bool = False,
    tts_provider: str | None = None,
) -> str:
    return tool_result_json(
        "vip_produce",
        ip_id=ip_id,
        manuscript_path=manuscript_path,
        tts_provider=tts_provider,
        confirm=confirm,
    )


def vip_mark_status_json(
    ip_id: str,
    episode_id: str,
    status: str,
    *,
    confirm: bool = False,
    platform_url: str | None = None,
) -> str:
    return tool_result_json(
        "vip_mark_status",
        ip_id=ip_id,
        episode_id=episode_id,
        status=status,
        platform_url=platform_url,
        confirm=confirm,
    )
