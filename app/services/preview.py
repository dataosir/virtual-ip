"""工厂页合成前短片试听（不入队、不落导出包）。"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from app.config import TTS_VOICE
from app.services.ambient import mix_ambient, normalize_ambient
from app.services.expressiveness import resolve_instruct, resolve_prosody
from app.services.ip_loader import load_ip
from app.services.prosody import sanitize_for_speech
from app.services.tts import synthesize_sync

# 试听截断：够判断音色，又够快
PREVIEW_MAX_CHARS = 120


def clip_for_preview(text: str, *, max_chars: int = PREVIEW_MAX_CHARS) -> str:
    raw = sanitize_for_speech(text or "").strip()
    if not raw:
        return ""
    if len(raw) <= max_chars:
        return raw
    cut = raw[:max_chars]
    # 尽量在句末切开
    for sep in ("。", "！", "？", "；", ".", "!", "?", "\n"):
        idx = cut.rfind(sep)
        if idx >= max_chars // 3:
            return cut[: idx + 1].strip()
    # 否则在逗号/空格处
    m = re.search(r"[,，、\s][^,，、\s]*$", cut)
    if m and m.start() >= max_chars // 3:
        return cut[: m.start()].strip()
    return cut.strip()


def preview_to_file(
    *,
    ip_id: str,
    text: str,
    out_path: Path,
    voice_id: str | None = None,
    reading_style: str | None = None,
    ambient: str | None = None,
    tts_provider: str | None = None,
) -> Path:
    """合成短片到 out_path；试听默认走 edge 以保证秒级响应。"""
    clip = clip_for_preview(text)
    if not clip:
        raise ValueError("没有可试听的文字")

    ip = load_ip(ip_id)
    profile = resolve_prosody(ip.prosody, preset_override=reading_style)
    voice = (voice_id or ip.voice_id or TTS_VOICE).strip() or TTS_VOICE
    instruct = resolve_instruct(ip_instruct=ip.tts_instruct, profile=profile)
    # 试听固定 edge：整集仍可用 CosyVoice；预览必须快
    provider = (tts_provider or "edge").strip().lower() or "edge"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = synthesize_sync(
        clip,
        out_path,
        voice=voice,
        provider=provider,
        rate=profile.rate,
        pitch=profile.pitch,
        jitter=profile.jitter,
        instruct=instruct,
        voice_ref=None,
    )
    kind = normalize_ambient(ambient)
    if kind == "off":
        return raw
    mixed = mix_ambient(raw, kind, raw.with_name(f"{raw.stem}-ambient.mp3"))
    if mixed != raw:
        raw.unlink(missing_ok=True)
    return mixed


def preview_temp_mp3(
    *,
    ip_id: str,
    text: str,
    voice_id: str | None = None,
    reading_style: str | None = None,
    ambient: str | None = None,
    tts_provider: str | None = None,
) -> Path:
    tmp = tempfile.NamedTemporaryFile(
        prefix="vip-preview-",
        suffix=".mp3",
        delete=False,
    )
    tmp.close()
    path = Path(tmp.name)
    try:
        return preview_to_file(
            ip_id=ip_id,
            text=text,
            out_path=path,
            voice_id=voice_id,
            reading_style=reading_style,
            ambient=ambient,
            tts_provider=tts_provider,
        )
    except Exception:
        path.unlink(missing_ok=True)
        raise
