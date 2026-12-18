"""批量入队：扫描已切好的文稿，跳过已有音频。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import EXPORT_DIR
from app.security import PathSecurityError, validate_ip_id
from app.services.jobs import enqueue_produce
from app.services.manuscript_loader import load_manuscript
from app.store import job_store

_TEXT_SUFFIXES = {".md", ".txt", ".markdown"}


def list_manuscript_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise FileNotFoundError(f"目录不存在: {directory}")
    files = [
        p
        for p in sorted(directory.iterdir())
        if p.is_file() and p.suffix.lower() in _TEXT_SUFFIXES
    ]
    return files


def expected_audio_exists(
    *,
    ip_id: str,
    manuscript_path: Path,
    export_root: Path | None = None,
    default_rights_kind: str | None = None,
    default_rights_source: str | None = None,
) -> tuple[str, Path | None]:
    """返回 (episode_id, 已存在的音频路径或 None)。"""
    try:
        ip_id = validate_ip_id(ip_id)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc
    ms = load_manuscript(
        manuscript_path,
        default_rights_kind=default_rights_kind,
        default_rights_source=default_rights_source,
    )
    out = (export_root or EXPORT_DIR) / ip_id / ms.episode_id
    stem = manuscript_path.stem
    for suffix in (".mp3", ".wav", ".m4a"):
        candidate = out / f"{stem}{suffix}"
        if candidate.is_file():
            return ms.episode_id, candidate
    # 兼容旧包 episode.*
    for suffix in (".mp3", ".wav", ".m4a"):
        legacy = out / f"episode{suffix}"
        if legacy.is_file():
            return ms.episode_id, legacy
    return ms.episode_id, None


def enqueue_batch(
    *,
    ip_id: str,
    manuscript_dir: Path | None = None,
    manuscript_paths: list[Path] | None = None,
    tts_provider: str | None = None,
    ambient: str | None = None,
    voice_id: str | None = None,
    reading_style: str | None = None,
    force: bool = False,
    default_rights_kind: str | None = None,
    default_rights_source: str | None = None,
    book_id: str | None = None,
) -> dict[str, Any]:
    try:
        ip_id = validate_ip_id(ip_id)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc
    paths: list[Path] = []
    if manuscript_paths:
        paths.extend(manuscript_paths)
    if manuscript_dir is not None:
        paths.extend(list_manuscript_files(manuscript_dir))
    # 去重保序
    seen: set[str] = set()
    unique: list[Path] = []
    for p in paths:
        key = str(p.resolve())
        if key in seen:
            continue
        seen.add(key)
        unique.append(p.resolve())

    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for path in unique:
        if not path.is_file():
            skipped.append(
                {
                    "manuscript_path": str(path),
                    "reason": "file_missing",
                }
            )
            continue
        active = job_store.find_active_job(
            ip_id=ip_id, manuscript_path=str(path)
        )
        if active is not None:
            skipped.append(
                {
                    "manuscript_path": str(path),
                    "reason": "job_pending",
                    "job_id": active["id"],
                }
            )
            continue
        episode_id, existing = expected_audio_exists(
            ip_id=ip_id,
            manuscript_path=path,
            default_rights_kind=default_rights_kind,
            default_rights_source=default_rights_source,
        )
        if existing is not None and not force:
            skipped.append(
                {
                    "manuscript_path": str(path),
                    "episode_id": episode_id,
                    "reason": "audio_exists",
                    "audio_path": str(existing),
                }
            )
            continue
        try:
            job = enqueue_produce(
                ip_id=ip_id,
                manuscript_path=str(path),
                tts_provider=tts_provider,
                ambient=ambient,
                voice_id=voice_id,
                reading_style=reading_style,
                default_rights_kind=default_rights_kind,
                default_rights_source=default_rights_source,
                book_id=book_id,
            )
        except job_store.DuplicateActiveJobError as exc:
            skipped.append(
                {
                    "manuscript_path": str(path),
                    "reason": "job_pending",
                    "job_id": exc.job_id,
                }
            )
            continue
        except job_store.QueueLimitError as exc:
            skipped.append(
                {
                    "manuscript_path": str(path),
                    "reason": "queue_full",
                    "detail": str(exc),
                }
            )
            continue
        queued.append(
            {
                "job_id": job["id"],
                "manuscript_path": str(path),
                "episode_id": episode_id,
                "status": "queued",
            }
        )

    return {
        "ok": True,
        "ip_id": ip_id,
        "queued": queued,
        "skipped": skipped,
        "queued_count": len(queued),
        "skipped_count": len(skipped),
    }
