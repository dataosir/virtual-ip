from __future__ import annotations

import logging
from pathlib import Path

from app.config import EXPORT_DIR, TTS_VOICE, ensure_dirs
from app.models.domain import EpisodePackage
from app.services.export import write_export_package
from app.services.ip_loader import load_ip
from app.services.labeling import build_spoken_script, resolve_disclosure
from app.services.manuscript_loader import load_manuscript
from app.services.rights_check import check_rights
from app.services.tts import synthesize_sync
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
) -> EpisodePackage:
    ensure_dirs()
    manuscript_path = manuscript_path.resolve()

    ip = load_ip(ip_id)
    manuscript = load_manuscript(manuscript_path)

    verdict = check_rights(manuscript)
    if not verdict.ok:
        raise PipelineError(verdict.reason)

    disclosure = resolve_disclosure(ip)
    spoken = build_spoken_script(body=manuscript.body, disclosure=disclosure)

    out_root = (export_root or EXPORT_DIR) / ip.id / manuscript.episode_id
    out_root.mkdir(parents=True, exist_ok=True)

    voice = ip.voice_id.strip() or TTS_VOICE
    raw_audio = out_root / "raw.mp3"
    audio_path = synthesize_sync(
        spoken,
        raw_audio,
        voice=voice,
        provider=tts_provider,
    )

    package = write_export_package(
        export_dir=out_root,
        ip=ip,
        manuscript=manuscript,
        audio_path=audio_path,
        disclosure=disclosure,
        spoken_script=spoken,
    )
    record_episode(package)
    logger.info(
        "produced %s/%s → %s",
        package.ip_id,
        package.episode_id,
        package.export_dir,
    )
    return package
