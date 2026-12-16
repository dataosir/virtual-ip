from __future__ import annotations

from app.config import AI_DISCLOSURE_ENABLED, AI_DISCLOSURE_TEXT
from app.models.domain import IpProfile


def resolve_disclosure(ip: IpProfile, override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    if ip.disclosure_line.strip():
        return ip.disclosure_line.strip()
    return AI_DISCLOSURE_TEXT


def build_spoken_script(
    *,
    body: str,
    disclosure: str,
    enabled: bool | None = None,
) -> str:
    """拼接开场 AI 标识口播 + 正文。"""
    use = AI_DISCLOSURE_ENABLED if enabled is None else enabled
    body = body.strip()
    if not use:
        return body
    line = disclosure.strip().rstrip("。") + "。"
    # 短停顿用中文逗号节奏，避免 TTS 连读糊掉标识
    return f"{line} …… {body}"
