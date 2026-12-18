from __future__ import annotations

from pathlib import Path

import yaml

from app.config import IP_DIR
from app.models.domain import IpProfile
from app.security import PathSecurityError, validate_ip_id


def load_ip(ip_id: str, ip_dir: Path | None = None) -> IpProfile:
    try:
        safe_id = validate_ip_id(ip_id)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc
    root = ip_dir or IP_DIR
    path = root / f"{safe_id}.yaml"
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

    try:
        profile_id = validate_ip_id(str(raw.get("id") or safe_id))
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc

    return IpProfile(
        id=profile_id,
        display_name=str(raw.get("display_name") or safe_id),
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
    names: list[str] = []
    for p in root.glob("*.yaml"):
        try:
            names.append(validate_ip_id(p.stem))
        except PathSecurityError:
            continue
    return sorted(names)
