from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app import __version__
from app.config import BASE_DIR, TTS_PROVIDER, ensure_dirs
from app.models.domain import EPISODE_STATUSES, EpisodeStatus
from app.services.ip_loader import list_ips
from app.services.manuscript_loader import load_manuscript
from app.services.rights_check import check_rights
from app.services.status import ALLOWED_TRANSITIONS
from app.services.pipeline import PipelineError, produce_episode
from app.services.status import StatusError
from app.store.episode_store import get_episode, list_episodes, update_status


@dataclass(frozen=True)
class VipToolSpec:
    name: str
    label: str
    description: str
    write: bool = False


P0_TOOL_CATALOG: list[VipToolSpec] = [
    VipToolSpec("vip_health", "健康检查", "TTS provider、版本、数据目录"),
    VipToolSpec("vip_list_ips", "IP 列表", "ips/*.yaml 中的 IP id"),
    VipToolSpec("vip_list_episodes", "节目列表", "可按 ip_id / status 过滤"),
    VipToolSpec("vip_get_episode", "节目详情", "单集 meta 与资产路径"),
    VipToolSpec("vip_rights_check", "权利预检", "只读检查文稿 rights，不调 TTS"),
    VipToolSpec("vip_get_upload_guide", "上传清单", "netease-upload.md 文本"),
    VipToolSpec("vip_tools_catalog", "工具目录", "列出工具（含受控写）"),
    VipToolSpec(
        "vip_produce",
        "受控产出",
        "produce 一集；必须 confirm=true",
        write=True,
    ),
    VipToolSpec(
        "vip_mark_status",
        "受控状态",
        "迁移状态；必须 confirm=true；uploaded 需 platform_url",
        write=True,
    ),
]

WRITE_TOOLS = frozenset(s.name for s in P0_TOOL_CATALOG if s.write)


def _ok(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, **payload}


def _err(message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error": message, **extra}


def _resolve_manuscript(path_str: str) -> Path:
    path = Path(path_str)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def execute_vip_tool(
    tool_name: str,
    *,
    ip_id: str | None = None,
    episode_id: str | None = None,
    status: str | None = None,
    manuscript_path: str | None = None,
    platform_url: str | None = None,
    tts_provider: str | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    ensure_dirs()

    if tool_name in WRITE_TOOLS and not confirm:
        return _err("写操作须 confirm=true（受控门禁）", tool=tool_name)

    if tool_name == "vip_health":
        return _ok(
            {
                "tool": tool_name,
                "status": "ok",
                "version": __version__,
                "tts_provider": TTS_PROVIDER,
                "base_dir": str(BASE_DIR),
            }
        )

    if tool_name == "vip_tools_catalog":
        return _ok(
            {
                "tool": tool_name,
                "tools": [
                    {
                        "name": s.name,
                        "label": s.label,
                        "description": s.description,
                        "write": s.write,
                    }
                    for s in P0_TOOL_CATALOG
                ],
                "statuses": list(EPISODE_STATUSES),
                "transitions": {k: sorted(v) for k, v in ALLOWED_TRANSITIONS.items()},
            }
        )

    if tool_name == "vip_list_ips":
        return _ok({"tool": tool_name, "ips": list_ips()})

    if tool_name == "vip_list_episodes":
        st: EpisodeStatus | None = None
        if status:
            if status not in EPISODE_STATUSES:
                return _err(f"非法 status: {status!r}", tool=tool_name)
            st = status  # type: ignore[assignment]
        rows = list_episodes(ip_id=ip_id or None, status=st)
        return _ok({"tool": tool_name, "episodes": rows})

    if tool_name == "vip_get_episode":
        if not ip_id or not episode_id:
            return _err("需要 ip_id 与 episode_id", tool=tool_name)
        row = get_episode(ip_id, episode_id)
        if row is None:
            return _err(f"未找到 {ip_id}/{episode_id}", tool=tool_name)
        return _ok({"tool": tool_name, "episode": row})

    if tool_name == "vip_rights_check":
        if not manuscript_path:
            return _err("需要 manuscript_path", tool=tool_name)
        path = _resolve_manuscript(manuscript_path)
        try:
            manuscript = load_manuscript(path)
        except (FileNotFoundError, ValueError) as exc:
            return _err(str(exc), tool=tool_name)
        verdict = check_rights(manuscript)
        return _ok(
            {
                "tool": tool_name,
                "rights_ok": verdict.ok,
                "reason": verdict.reason,
                "episode_id": manuscript.episode_id,
                "title": manuscript.title,
                "rights_kind": manuscript.rights.kind,
                "source": manuscript.rights.source,
            }
        )

    if tool_name == "vip_get_upload_guide":
        if not ip_id or not episode_id:
            return _err("需要 ip_id 与 episode_id", tool=tool_name)
        row = get_episode(ip_id, episode_id)
        if row is None:
            return _err(f"未找到 {ip_id}/{episode_id}", tool=tool_name)
        guide = Path(row.get("upload_guide_path") or "")
        if not guide.is_file():
            fallback = Path(row["export_dir"]) / "netease-upload.md"
            guide = fallback if fallback.is_file() else guide
        if not guide.is_file():
            return _err("上传清单不存在", tool=tool_name)
        text = guide.read_text(encoding="utf-8")
        return _ok(
            {
                "tool": tool_name,
                "ip_id": ip_id,
                "episode_id": episode_id,
                "path": str(guide),
                "text": text,
            }
        )

    if tool_name == "vip_produce":
        if not ip_id or not manuscript_path:
            return _err("需要 ip_id 与 manuscript_path", tool=tool_name)
        path = _resolve_manuscript(manuscript_path)
        try:
            package = produce_episode(
                ip_id=ip_id,
                manuscript_path=path,
                tts_provider=tts_provider,
            )
        except (PipelineError, FileNotFoundError, ValueError) as exc:
            return _err(str(exc), tool=tool_name)
        return _ok(
            {
                "tool": tool_name,
                "confirmed": True,
                "ip_id": package.ip_id,
                "episode_id": package.episode_id,
                "title": package.title,
                "audio_path": str(package.audio_path),
                "export_dir": str(package.export_dir),
                "status": "produced",
            }
        )

    if tool_name == "vip_mark_status":
        if not ip_id or not episode_id or not status:
            return _err("需要 ip_id、episode_id、status", tool=tool_name)
        if status not in EPISODE_STATUSES:
            return _err(f"非法 status: {status!r}", tool=tool_name)
        try:
            row = update_status(
                ip_id,
                episode_id,
                status,  # type: ignore[arg-type]
                platform_url=platform_url,
            )
        except (LookupError, StatusError) as exc:
            return _err(str(exc), tool=tool_name)
        return _ok({"tool": tool_name, "confirmed": True, "episode": row})

    return _err(f"未知工具: {tool_name}", tool=tool_name)


def tool_result_json(
    tool_name: str,
    *,
    ip_id: str | None = None,
    episode_id: str | None = None,
    status: str | None = None,
    manuscript_path: str | None = None,
    platform_url: str | None = None,
    tts_provider: str | None = None,
    confirm: bool = False,
) -> str:
    return json.dumps(
        execute_vip_tool(
            tool_name,
            ip_id=ip_id,
            episode_id=episode_id,
            status=status,
            manuscript_path=manuscript_path,
            platform_url=platform_url,
            tts_provider=tts_provider,
            confirm=confirm,
        ),
        ensure_ascii=False,
    )
