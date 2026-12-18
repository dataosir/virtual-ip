from __future__ import annotations

import logging
from pathlib import Path

from app.config import BASE_DIR, EXPORT_DIR, TTS_VOICE, ensure_dirs
from app.models.domain import EpisodePackage
from app.services.ambient import mix_ambient, normalize_ambient
from app.services.export import write_export_package
from app.services.expressiveness import resolve_instruct, resolve_prosody
from app.services.ip_loader import load_ip
from app.services.labeling import build_spoken_script, resolve_disclosure
from app.services.manuscript_loader import load_manuscript
from app.services.rights_check import check_rights
from app.services.tts import synthesize_sync
from app.services.usage import consume_budget, release_budget
from app.store.episode_store import record_episode

logger = logging.getLogger(__name__)


class PipelineError(Exception):
    """业务可预期错误（权利拦截等）。"""


def produce_episode(
    *,
    ip_id: str,
    manuscript_path: Path,
    export_root: Path | None = None,
    tts_provider: str | None = None,
    ambient: str | None = None,
    voice_id: str | None = None,
    reading_style: str | None = None,
    default_rights_kind: str | None = None,
    default_rights_source: str | None = None,
) -> EpisodePackage:
    ensure_dirs()
    manuscript_path = manuscript_path.resolve()

    ip = load_ip(ip_id)
    manuscript = load_manuscript(
        manuscript_path,
        default_rights_kind=default_rights_kind,
        default_rights_source=default_rights_source,
    )

    verdict = check_rights(manuscript)
    if not verdict.ok:
        raise PipelineError(verdict.reason)

    prosody_profile = resolve_prosody(ip.prosody, preset_override=reading_style)
    disclosure = resolve_disclosure(ip)
    spoken = build_spoken_script(
        body=manuscript.body,
        disclosure=disclosure,
        prosody_profile=prosody_profile,
    )

    out_root = (export_root or EXPORT_DIR) / ip.id / manuscript.episode_id
    out_root.mkdir(parents=True, exist_ok=True)

    voice = (voice_id or ip.voice_id or TTS_VOICE).strip() or TTS_VOICE
    instruct = resolve_instruct(
        ip_instruct=ip.tts_instruct,
        profile=prosody_profile,
    )
    voice_ref = _resolve_voice_ref(ip.voice_ref)
    # 先原子预扣当日字符预算；TTS 失败则退回，避免重试反复占额度
    budget_chars = len(spoken)
    consume_budget(tts_provider, budget_chars)
    raw_audio = out_root / "raw.mp3"
    try:
        audio_path = synthesize_sync(
            spoken,
            raw_audio,
            voice=voice,
            provider=tts_provider,
            rate=prosody_profile.rate,
            pitch=prosody_profile.pitch,
            jitter=prosody_profile.jitter,
            instruct=instruct,
            voice_ref=voice_ref,
        )
    except Exception:
        release_budget(tts_provider, budget_chars)
        raise
    try:
        ambient_kind = normalize_ambient(ambient)
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc
    if ambient_kind != "off":
        audio_path = mix_ambient(
            audio_path, ambient_kind, out_root / "mixed.mp3"
        )

    package = write_export_package(
        export_dir=out_root,
        ip=ip,
        manuscript=manuscript,
        audio_path=audio_path,
        disclosure=disclosure,
        spoken_script=spoken,
        voice_id=voice,
    )
    record_episode(package)
    logger.info(
        "produced %s/%s → %s",
        package.ip_id,
        package.episode_id,
        package.export_dir,
    )
    return package


def _resolve_voice_ref(raw: str) -> Path | None:
    text = (raw or "").strip()
    if not text:
        return None
    path = Path(text)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path if path.is_file() else None
