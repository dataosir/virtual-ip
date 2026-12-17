from __future__ import annotations

from app.config import (
    AI_DISCLOSURE_ENABLED,
    AI_DISCLOSURE_TEXT,
    TTS_PAUSE_DISCLOSURE_MS,
    TTS_PAUSE_PARAGRAPH_MS,
    TTS_PAUSE_SENTENCE_MS,
    TTS_PROSODY_ENABLED,
)
from app.models.domain import IpProfile
from app.services.expressiveness import ProsodyProfile
from app.services.prosody import enrich_spoken_script, sanitize_for_speech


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
    prosody: bool | None = None,
    prosody_profile: ProsodyProfile | None = None,
) -> str:
    """拼接开场 AI 标识口播 + 正文，并按需插入停顿标记。"""
    use = AI_DISCLOSURE_ENABLED if enabled is None else enabled
    body = sanitize_for_speech(body)
    if not use:
        script = body
    else:
        line = disclosure.strip().rstrip("。") + "。"
        script = f"{line} …… {body}"

    use_prosody = TTS_PROSODY_ENABLED if prosody is None else prosody
    if prosody_profile is not None:
        sentence_ms = prosody_profile.sentence_pause_ms
        paragraph_ms = prosody_profile.paragraph_pause_ms
        disclosure_ms = prosody_profile.disclosure_pause_ms
    else:
        sentence_ms = TTS_PAUSE_SENTENCE_MS
        paragraph_ms = TTS_PAUSE_PARAGRAPH_MS
        disclosure_ms = TTS_PAUSE_DISCLOSURE_MS

    return enrich_spoken_script(
        script,
        enabled=use_prosody,
        sentence_pause_ms=sentence_ms,
        paragraph_pause_ms=paragraph_ms,
        disclosure_pause_ms=disclosure_ms,
    )
