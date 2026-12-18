"""进程内异步 produce worker（可配置并行）+ 巡检闭环。"""

from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path

from app.config import (
    BASE_DIR,
    JOB_HEARTBEAT_INTERVAL_SECONDS,
    JOB_MAX_RETRIES,
    JOB_RETRY_BASE_SECONDS,
    JOB_RETRY_MAX_SECONDS,
    JOB_STALE_RUNNING_SECONDS,
    JOB_SWEEP_INTERVAL_SECONDS,
    JOB_WORKER_COUNT,
    WORKER_SHUTDOWN_TIMEOUT_SECONDS,
)
from app.security import (
    PathSecurityError,
    manuscript_roots,
    resolve_path_within,
)
from app.services.pipeline import PipelineError, produce_episode
from app.services.usage import BudgetExceededError
from app.store import job_store
from app.trace import get_trace_id, normalize_trace_id, trace_context

logger = logging.getLogger(__name__)

_wake = threading.Event()
_stop = threading.Event()
_threads: list[threading.Thread] = []
_sweep_thread: threading.Thread | None = None
_lock = threading.Lock()
_stale_lock = threading.Lock()
_last_stale_check = 0.0


def enqueue_produce(
    *,
    ip_id: str,
    manuscript_path: str,
    tts_provider: str | None = None,
    ambient: str | None = None,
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
        ambient=ambient,
        voice_id=voice_id,
        default_rights_kind=default_rights_kind,
        default_rights_source=default_rights_source,
        reading_style=reading_style,
        book_id=book_id,
        trace_id=resolved_trace or None,
    )
    _wake.set()
    return job


def worker_count() -> int:
    with _lock:
        return sum(1 for t in _threads if t.is_alive())


def start_worker() -> None:
    global _sweep_thread, _last_stale_check
    with _lock:
        alive = [t for t in _threads if t.is_alive()]
        if len(alive) >= JOB_WORKER_COUNT and (
            _sweep_thread is not None and _sweep_thread.is_alive()
        ):
            return
        n = job_store.requeue_stale_running(
            older_than_seconds=JOB_STALE_RUNNING_SECONDS
        )
        if n:
            logger.warning("requeued %s stale running job(s) on start", n)
        reopened = job_store.reopen_transient_failures(limit=100)
        if reopened:
            logger.info("reopened %s transient failed job(s) on start", reopened)
        _stop.clear()
        _last_stale_check = 0.0
        _threads[:] = [t for t in _threads if t.is_alive()]
        need = JOB_WORKER_COUNT - len(_threads)
        for i in range(need):
            idx = len(_threads) + 1
            t = threading.Thread(
                target=_loop,
                name=f"vip-produce-worker-{idx}",
                daemon=True,
                args=(idx,),
            )
            t.start()
            _threads.append(t)
        if _sweep_thread is None or not _sweep_thread.is_alive():
            _sweep_thread = threading.Thread(
                target=_sweep_loop,
                name="vip-job-sweeper",
                daemon=True,
            )
            _sweep_thread.start()
        logger.info(
            "produce workers started count=%s sweep_every=%ss",
            len(_threads),
            JOB_SWEEP_INTERVAL_SECONDS,
        )


def stop_worker(*, join_timeout: float | None = None) -> None:
    """请求停机并等待当前任务完成；超时后由下次启动按租约回收。"""
    global _sweep_thread
    _stop.set()
    _wake.set()
    timeout = (
        WORKER_SHUTDOWN_TIMEOUT_SECONDS if join_timeout is None else join_timeout
    )
    with _lock:
        threads = list(_threads)
        sweep = _sweep_thread
    deadline = time.monotonic() + max(0.1, float(timeout))
    for t in threads:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        t.join(timeout=remaining)
    if sweep is not None and sweep.is_alive():
        remaining = deadline - time.monotonic()
        if remaining > 0:
            sweep.join(timeout=remaining)
    still = [t for t in threads if t.is_alive()]
    if still or (sweep is not None and sweep.is_alive()):
        logger.warning(
            "produce worker(s) did not finish within %.1fs; stale jobs will be requeued on restart",
            timeout,
        )
    with _lock:
        _threads[:] = [t for t in _threads if t.is_alive()]
        if sweep is not None and not sweep.is_alive():
            _sweep_thread = None


def _resolve_path(raw: str) -> Path:
    try:
        return resolve_path_within(raw, manuscript_roots(), base_dir=BASE_DIR)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc


def _maybe_requeue_stale() -> None:
    global _last_stale_check
    now = time.monotonic()
    with _stale_lock:
        if now - _last_stale_check < 15.0:
            return
        _last_stale_check = now
    reclaimed = job_store.requeue_stale_running(
        older_than_seconds=JOB_STALE_RUNNING_SECONDS
    )
    if reclaimed:
        logger.warning("requeued %s stale running job(s)", reclaimed)
        _wake.set()


def _loop(worker_id: int) -> None:
    while not _stop.is_set():
        _maybe_requeue_stale()
        try:
            job = job_store.claim_next()
        except Exception:  # noqa: BLE001 — 含 sqlite locked；退避后重试
            logger.warning("worker-%s claim_next failed", worker_id, exc_info=True)
            time.sleep(0.2)
            continue
        if job is None:
            _wake.wait(timeout=1.0)
            _wake.clear()
            continue
        logger.debug("worker-%s claimed job %s", worker_id, job["id"])
        _run_job(job)


def _sweep_loop() -> None:
    while not _stop.wait(JOB_SWEEP_INTERVAL_SECONDS):
        try:
            _sweep_once()
        except Exception:  # noqa: BLE001 — 巡检失败不拖垮 worker
            logger.exception("job sweep failed")


def _sweep_once() -> None:
    requeued = job_store.requeue_stale_running(
        older_than_seconds=JOB_STALE_RUNNING_SECONDS
    )
    reopened = job_store.reopen_transient_failures(limit=80)
    filled = 0
    try:
        from app.services.book_import import fill_incomplete_books

        filled = fill_incomplete_books(limit_books=20)
    except Exception:  # noqa: BLE001
        logger.exception("fill incomplete books failed")
    if requeued or reopened or filled:
        logger.info(
            "sweep requeued=%s reopened=%s filled_chapters=%s",
            requeued,
            reopened,
            filled,
        )
        _wake.set()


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


def _fill_book_after_job(job: dict) -> None:
    book_id = str(job.get("book_id") or "").strip()
    ip_id = str(job.get("ip_id") or "").strip()
    if not book_id or not ip_id:
        return
    try:
        from app.services.book_import import fill_incomplete_book

        result = fill_incomplete_book(ip_id=ip_id, book_id=book_id)
        queued = int(result.get("queued_count") or 0)
        if queued:
            logger.info(
                "auto-filled %s chapter job(s) for book %s/%s",
                queued,
                ip_id,
                book_id,
            )
            _wake.set()
    except Exception:  # noqa: BLE001
        logger.debug(
            "fill book after job failed ip=%s book=%s",
            ip_id,
            book_id,
            exc_info=True,
        )


def _run_job(job: dict) -> None:
    job_id = job["id"]
    tid = normalize_trace_id(str(job.get("trace_id") or ""))
    heartbeat_stop = threading.Event()

    def _heartbeat() -> None:
        while not heartbeat_stop.wait(JOB_HEARTBEAT_INTERVAL_SECONDS):
            try:
                job_store.touch_running_job(job_id)
            except Exception:  # noqa: BLE001 — 心跳失败不打断合成
                logger.debug("job %s heartbeat failed", job_id, exc_info=True)

    heartbeat = threading.Thread(
        target=_heartbeat, name=f"vip-job-heartbeat-{job_id[:8]}", daemon=True
    )
    heartbeat.start()
    with trace_context(tid or None):
        try:
            path = _resolve_path(job["manuscript_path"])
            tts = job.get("tts_provider") or None
            if tts == "":
                tts = None
            ambient = job.get("ambient") or None
            if ambient == "":
                ambient = None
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
                ambient=ambient,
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
        except BudgetExceededError as exc:
            job_store.mark_failed(job_id, str(exc))
            logger.warning("job %s stopped by TTS budget: %s", job_id, exc)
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
        finally:
            heartbeat_stop.set()
            heartbeat.join(timeout=1.0)
            _fill_book_after_job(job)
