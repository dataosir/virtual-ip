"""并行 worker、stale 重入队、瞬时失败重开、预算退回。"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest

from app.models.domain import EpisodePackage
from app.services import jobs as jobs_mod
from app.services import usage
from app.store import episode_store, job_store

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample-content/ep01-gongban-duanwen.md"


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "episodes.db"
    monkeypatch.setattr(episode_store, "DB_PATH", path)
    return tmp_path


def _fake_package(export: Path) -> EpisodePackage:
    export.mkdir(parents=True, exist_ok=True)
    audio = export / "episode.wav"
    audio.write_bytes(b"RIFF")
    return EpisodePackage(
        ip_id="demo-reader",
        episode_id="ep01",
        title="雨停之后",
        export_dir=export,
        audio_path=audio,
        meta_path=export / "meta.json",
        upload_guide_path=export / "netease-upload.md",
        rights_kind="public_domain",
        voice_id="mock",
        disclosure="AI",
    )


def test_claim_next_is_exclusive_under_contention(db: Path):
    for i in range(8):
        job_store.create_job(
            ip_id="demo-reader",
            manuscript_path=str(db / f"ch{i:02d}.md"),
        )
    claimed: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(4):
            job = job_store.claim_next()
            if job is None:
                return
            with lock:
                claimed.append(job["id"])

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert len(claimed) == 8
    assert len(set(claimed)) == 8


def test_requeue_stale_running_returns_to_queued(db: Path):
    job = jobs_mod.enqueue_produce(
        ip_id="demo-reader",
        manuscript_path=str(SAMPLE),
    )
    claimed = job_store.claim_next()
    assert claimed is not None
    with sqlite3.connect(episode_store.DB_PATH) as conn:
        conn.execute(
            "UPDATE produce_jobs SET started_at=?, updated_at=? WHERE id=?",
            ("2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00+00:00", job["id"]),
        )
        conn.commit()
    n = job_store.requeue_stale_running(older_than_seconds=60)
    assert n == 1
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "queued"
    assert "自动重新排队" in row["error"]
    assert int(row["retry_count"] or 0) == 0


def test_reopen_transient_failures(db: Path):
    job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=str(SAMPLE),
    )
    job_store.mark_failed(job["id"], "任务中断（服务重启或超时残留），请重试")
    n = job_store.reopen_transient_failures(limit=10)
    assert n == 1
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "queued"
    assert int(row["retry_count"] or 0) == 0

    permanent = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=str(db / "other.md"),
    )
    job_store.mark_failed(permanent["id"], "权利未通过：unauthorized")
    assert job_store.reopen_transient_failures(limit=10) == 0
    assert job_store.get_job(permanent["id"])["status"] == "failed"


def test_parallel_workers_drain_queue(db: Path, monkeypatch: pytest.MonkeyPatch):
    import app.config as config

    upload = db / "uploads"
    upload.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "UPLOAD_DIR", upload)

    export = db / "exports" / "demo-reader" / "ep01"
    pkg = _fake_package(export)
    active = {"n": 0, "peak": 0}
    lock = threading.Lock()

    def fake_produce(**kwargs):
        with lock:
            active["n"] += 1
            active["peak"] = max(active["peak"], active["n"])
        try:
            time.sleep(0.25)
            return pkg
        finally:
            with lock:
                active["n"] -= 1

    monkeypatch.setattr(jobs_mod, "produce_episode", fake_produce)
    monkeypatch.setattr(jobs_mod, "JOB_WORKER_COUNT", 3)
    monkeypatch.setattr(jobs_mod, "JOB_SWEEP_INTERVAL_SECONDS", 60)

    for i in range(3):
        p = upload / f"ms-{i}.md"
        p.write_text(SAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
        jobs_mod.enqueue_produce(
            ip_id="demo-reader",
            manuscript_path=str(p),
            tts_provider="mock",
        )

    jobs_mod.start_worker()
    try:
        deadline = time.time() + 8
        while time.time() < deadline:
            counts = job_store.count_by_status()
            if counts.get("succeeded", 0) >= 3:
                break
            time.sleep(0.05)
        assert job_store.count_by_status().get("succeeded", 0) >= 3
        assert active["peak"] >= 2
        assert jobs_mod.worker_count() >= 2
    finally:
        jobs_mod.stop_worker(join_timeout=3)


def test_release_budget_on_tts_failure(db: Path, monkeypatch: pytest.MonkeyPatch):
    import app.config as config
    from app.services import pipeline

    monkeypatch.setattr(
        config, "TTS_DAILY_CHAR_LIMITS", {"edge": 1000, "mock": 0}
    )
    monkeypatch.setattr(config, "EXPORT_DIR", db / "exports")

    def boom(*args, **kwargs):
        raise RuntimeError("edge down")

    monkeypatch.setattr(pipeline, "synthesize_sync", boom)
    with pytest.raises(RuntimeError, match="edge down"):
        pipeline.produce_episode(
            ip_id="demo-reader",
            manuscript_path=SAMPLE,
            tts_provider="edge",
        )
    assert usage.daily_usage("edge").get("edge", 0) == 0


def test_fill_incomplete_book_only_pending(db: Path, monkeypatch: pytest.MonkeyPatch):
    import app.config as config
    from app.services import book_import

    monkeypatch.setattr(config, "UPLOAD_DIR", db / "uploads")
    monkeypatch.setattr(config, "EXPORT_DIR", db / "exports")

    meta = book_import.save_book(
        (
            "# 试书\n\n"
            "## 第一章\n\n正文一。\n\n"
            "## 第二章\n\n正文二。\n"
        ).encode(),
        "试书.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    ch0 = meta["chapters"][0]
    job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch0["manuscript_path"],
        book_id=meta["book_id"],
    )
    # 第二章从未入队 → pending，应被补队
    result = book_import.fill_incomplete_book(
        ip_id="demo-reader", book_id=meta["book_id"]
    )
    assert result["queued_count"] == 1
    assert Path(result["queued"][0]["manuscript_path"]).name.endswith("第二章") or (
        "ch002" in result["queued"][0]["manuscript_path"]
    )
