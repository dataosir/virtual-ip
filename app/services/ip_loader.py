from __future__ import annotations

from pathlib import Path

import yaml

from app.config import IP_DIR
from app.models.domain import IpProfile


def load_ip(ip_id: str, ip_dir: Path | None = None) -> IpProfile:
    root = ip_dir or IP_DIR
    path = root / f"{ip_id}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"IP 配置不存在: {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"IP YAML 格式错误: {path}")

    voice_scheme = str(raw.get("voice_scheme") or "synthetic_original")
    if voice_scheme not in {"synthetic_original", "clone_self", "clone_other"}:
        raise ValueError(f"不支持的 voice_scheme: {voice_scheme}")
    if voice_scheme == "clone_other":
        raise ValueError("clone_other 默认禁用（合规预 Kill）；请改用 synthetic_original 或 clone_self")

    prosody_raw = raw.get("prosody") or {}
    if not isinstance(prosody_raw, dict):
        prosody_raw = {}

    return IpProfile(
        id=str(raw.get("id") or ip_id),
        display_name=str(raw.get("display_name") or ip_id),
        persona=str(raw.get("persona") or ""),
        voice_scheme=voice_scheme,  # type: ignore[arg-type]
        voice_id=str(raw.get("voice_id") or ""),
        taboos=list(raw.get("taboos") or []),
        visual_anchor=str(raw.get("visual_anchor") or ""),
        disclosure_line=str(raw.get("disclosure_line") or ""),
        prosody=dict(prosody_raw),
        voice_ref=str(raw.get("voice_ref") or "").strip(),
        tts_instruct=str(raw.get("tts_instruct") or "").strip(),
    )


def list_ips(ip_dir: Path | None = None) -> list[str]:
    root = ip_dir or IP_DIR
    if not root.is_dir():
        return []
    return sorted(p.stem for p in root.glob("*.yaml"))
