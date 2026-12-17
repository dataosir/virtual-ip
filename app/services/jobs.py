"""进程内异步 produce worker（单线程串行）。"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from app.config import BASE_DIR
from app.services.pipeline import PipelineError, produce_episode
from app.store import job_store

logger = logging.getLogger(__name__)

_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()


def enqueue_produce(
    *,
    ip_id: str,
    manuscript_path: str,
    tts_provider: str | None = None,
    voice_id: str | None = None,
    default_rights_kind: str | None = None,
    default_rights_source: str | None = None,
    reading_style: str | None = None,
    book_id: str | None = None,
) -> dict:
    job = job_store.create_job(
        ip_id=ip_id,
        manuscript_path=manuscript_path,
        tts_provider=tts_provider,
        voice_id=voice_id,
        default_rights_kind=default_rights_kind,
        default_rights_source=default_rights_source,
        reading_style=reading_style,
        book_id=book_id,
    )
    _wake.set()
    return job


def start_worker() -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        n = job_store.fail_stale_running(older_than_seconds=1800)
        if n:
            logger.warning("reclaimed %s stale running job(s)", n)
        _stop.clear()
        _thread = threading.Thread(
            target=_loop,
            name="vip-produce-worker",
            daemon=True,
        )
        _thread.start()
        logger.info("produce worker started")


def stop_worker(*, join_timeout: float = 2.0) -> None:
    _stop.set()
    _wake.set()
    t = _thread
    if t is not None and t.is_alive():
        t.join(timeout=join_timeout)


def _resolve_path(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _loop() -> None:
    while not _stop.is_set():
        job = job_store.claim_next()
        if job is None:
            _wake.wait(timeout=1.0)
            _wake.clear()
            continue
        _run_job(job)


def _run_job(job: dict) -> None:
    job_id = job["id"]
    try:
        path = _resolve_path(job["manuscript_path"])
        tts = job.get("tts_provider") or None
        if tts == "":
            tts = None
        voice = job.get("voice_id") or None
        if voice == "":
            voice = None
        rights_kind = job.get("default_rights_kind") or None
        if rights_kind == "":
            rights_kind = None
        rights_source = job.get("default_rights_source") or None
        if rights_source == "":
            rights_source = None
        style = job.get("reading_style") or None
        if style == "":
            style = None
        package = produce_episode(
            ip_id=job["ip_id"],
            manuscript_path=path,
            tts_provider=tts,
            voice_id=voice,
            reading_style=style,
            default_rights_kind=rights_kind,
            default_rights_source=rights_source,
        )
        job_store.mark_succeeded(
            job_id,
            episode_id=package.episode_id,
            title=package.title,
            audio_path=str(package.audio_path),
            export_dir=str(package.export_dir),
            upload_guide_path=str(package.upload_guide_path),
        )
        logger.info(
            "job %s succeeded %s/%s",
            job_id,
            package.ip_id,
            package.episode_id,
        )
    except (FileNotFoundError, PipelineError, ValueError, OSError, RuntimeError) as exc:
        job_store.mark_failed(job_id, str(exc))
        logger.warning("job %s failed: %s", job_id, exc)
    except Exception as exc:  # noqa: BLE001 — 任务不可拖垮 worker
        job_store.mark_failed(job_id, f"unexpected: {exc}")
        logger.exception("job %s unexpected failure", job_id)
