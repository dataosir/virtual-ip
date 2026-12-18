"""进程内异步 produce worker（单线程串行）。"""

from __future__ import annotations

import logging
import random
import threading
from pathlib import Path

from app.config import (
    BASE_DIR,
    JOB_MAX_RETRIES,
    JOB_RETRY_BASE_SECONDS,
    JOB_RETRY_MAX_SECONDS,
)
from app.security import (
    PathSecurityError,
    manuscript_roots,
    resolve_path_within,
)
from app.services.pipeline import PipelineError, produce_episode
from app.store import job_store
from app.trace import get_trace_id, normalize_trace_id, trace_context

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
    trace_id: str | None = None,
) -> dict:
    current = get_trace_id()
    resolved_trace = normalize_trace_id(trace_id) or (
        current if current != "-" else ""
    )
    job = job_store.create_job(
        ip_id=ip_id,
        manuscript_path=manuscript_path,
        tts_provider=tts_provider,
        voice_id=voice_id,
        default_rights_kind=default_rights_kind,
        default_rights_source=default_rights_source,
        reading_style=reading_style,
        book_id=book_id,
        trace_id=resolved_trace or None,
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
    try:
        return resolve_path_within(raw, manuscript_roots(), base_dir=BASE_DIR)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc


def _loop() -> None:
    while not _stop.is_set():
        job = job_store.claim_next()
        if job is None:
            _wake.wait(timeout=1.0)
            _wake.clear()
            continue
        _run_job(job)


def _retry_delay_seconds(retry_number: int) -> float:
    """指数退避 + 区间随机抖动，保证每次重试间隔不一致。"""
    attempt = max(1, int(retry_number))
    base = max(0.1, float(JOB_RETRY_BASE_SECONDS))
    cap = max(base, float(JOB_RETRY_MAX_SECONDS))
    low = min(cap, base * (2 ** (attempt - 1)))
    high = min(cap, base * (2**attempt))
    if high <= low:
        high = min(cap, low * 1.5)
    if high <= low:
        return round(low, 2)
    return round(random.uniform(low, high), 2)


def _handle_job_failure(job: dict, message: str) -> None:
    job_id = job["id"]
    retry_count = int(job.get("retry_count") or 0)
    raw_max = job.get("max_retries")
    max_retries = JOB_MAX_RETRIES if raw_max is None else int(raw_max)
    max_retries = max(0, max_retries)
    if retry_count < max_retries:
        attempt = retry_count + 1
        delay = _retry_delay_seconds(attempt)
        job_store.schedule_retry(job_id, error=message, delay_seconds=delay)
        logger.warning(
            "job %s failed (attempt %s/%s), retry in %.1fs: %s",
            job_id,
            attempt,
            max_retries,
            delay,
            message,
        )
        _wake.set()
    else:
        job_store.mark_failed(job_id, message)
        logger.warning(
            "job %s failed permanently after %s retry(ies): %s",
            job_id,
            retry_count,
            message,
        )


def _run_job(job: dict) -> None:
    job_id = job["id"]
    tid = normalize_trace_id(str(job.get("trace_id") or ""))
    with trace_context(tid or None):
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
        except (
            FileNotFoundError,
            PipelineError,
            ValueError,
            OSError,
            RuntimeError,
        ) as exc:
            _handle_job_failure(job, str(exc))
        except Exception as exc:
            logger.exception("job %s unexpected failure", job_id)
            _handle_job_failure(job, f"unexpected: {exc}")
