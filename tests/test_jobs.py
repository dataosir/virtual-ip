"""异步 produce job：入队、成功、失败。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.domain import EpisodePackage
from app.services import jobs as jobs_mod
from app.services.pipeline import PipelineError
from app.store import episode_store, job_store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "episodes.db"
    monkeypatch.setattr(episode_store, "DB_PATH", path)
    return tmp_path


def _fake_package(export: Path, *, ip_id: str = "demo-reader") -> EpisodePackage:
    export.mkdir(parents=True, exist_ok=True)
    audio = export / "episode.wav"
    audio.write_bytes(b"RIFF")
    return EpisodePackage(
        ip_id=ip_id,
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


def test_enqueue_and_succeed(db: Path, monkeypatch: pytest.MonkeyPatch):
    export = db / "exports" / "demo-reader" / "ep01"
    pkg = _fake_package(export)

    def fake_produce(*, ip_id, manuscript_path, tts_provider=None, export_root=None, **kwargs):
        return pkg

    monkeypatch.setattr(jobs_mod, "produce_episode", fake_produce)
    job = jobs_mod.enqueue_produce(
        ip_id="demo-reader",
        manuscript_path=str(ROOT / "sample-content/ep01-gongban-duanwen.md"),
        tts_provider="mock",
    )
    assert job["status"] == "queued"
    claimed = job_store.claim_next()
    assert claimed is not None
    assert claimed["id"] == job["id"]
    jobs_mod._run_job(claimed)
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "succeeded"
    assert row["episode_id"] == "ep01"
    assert row["audio_path"] == str(pkg.audio_path)


def test_fail_stale_running(db: Path):
    job = jobs_mod.enqueue_produce(
        ip_id="demo-reader",
        manuscript_path=str(ROOT / "sample-content/ep01-gongban-duanwen.md"),
    )
    claimed = job_store.claim_next()
    assert claimed is not None
    assert claimed["status"] == "running"
    # 伪造很久以前的 started_at
    import sqlite3

    from app.store.episode_store import DB_PATH

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "UPDATE produce_jobs SET started_at=?, updated_at=? WHERE id=?",
            ("2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00+00:00", job["id"]),
        )
        conn.commit()
    n = job_store.fail_stale_running(older_than_seconds=60)
    assert n == 1
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "failed"
    assert "中断" in row["error"]


def _make_due(job_id: str) -> None:
    import sqlite3

    from app.store.episode_store import DB_PATH

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "UPDATE produce_jobs SET next_retry_at='' WHERE id=?", (job_id,)
        )
        conn.commit()


def test_enqueue_and_fail_retries_then_final_fail(
    db: Path, monkeypatch: pytest.MonkeyPatch
):
    def boom(**kwargs):
        raise PipelineError("权利未通过")

    monkeypatch.setattr(jobs_mod, "produce_episode", boom)
    job = jobs_mod.enqueue_produce(
        ip_id="demo-reader",
        manuscript_path=str(ROOT / "sample-content/ep01-gongban-duanwen.md"),
    )
    claimed = job_store.claim_next()
    assert claimed is not None
    jobs_mod._run_job(claimed)
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "queued"
    assert row["retry_count"] == 1
    assert row["next_retry_at"]
    assert "权利" in row["error"]
    # 延迟未到不可领取
    assert job_store.claim_next() is None

    for expected_retry in (2, 3):
        _make_due(job["id"])
        claimed = job_store.claim_next()
        assert claimed is not None
        jobs_mod._run_job(claimed)
        row = job_store.get_job(job["id"])
        assert row is not None
        assert row["status"] == "queued"
        assert row["retry_count"] == expected_retry

    # 第 4 次失败（已重试 3 次）→ 最终失败
    _make_due(job["id"])
    claimed = job_store.claim_next()
    assert claimed is not None
    jobs_mod._run_job(claimed)
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "failed"
    assert row["retry_count"] == 3
    assert row["next_retry_at"] == ""
    assert "权利" in row["error"]


def test_http_jobs_and_health(db: Path, monkeypatch: pytest.MonkeyPatch):
    export = db / "exports" / "demo-reader" / "ep01"
    pkg = _fake_package(export)

    def fake_produce(*, ip_id, manuscript_path, tts_provider=None, export_root=None, **kwargs):
        return pkg

    monkeypatch.setattr(jobs_mod, "produce_episode", fake_produce)

    with TestClient(app) as client:
        res = client.post(
            "/api/jobs/produce",
            json={
                "ip_id": "demo-reader",
                "manuscript_path": "sample-content/ep01-gongban-duanwen.md",
                "tts_provider": "mock",
            },
        )
        assert res.status_code == 200
        job_id = res.json()["job_id"]
        assert res.json()["status"] == "queued"

        deadline = time.time() + 5
        body = None
        while time.time() < deadline:
            poll = client.get(f"/api/jobs/{job_id}")
            assert poll.status_code == 200
            body = poll.json()
            if body["status"] in {"succeeded", "failed"}:
                break
            time.sleep(0.05)

        assert body is not None
        assert body["status"] == "succeeded"
        assert body["episode_id"] == "ep01"

        health = client.get("/api/health").json()
        assert health["jobs"]["succeeded"] >= 1


def test_duplicate_active_job_rejected_but_failed_can_retry(db: Path):
    manuscript = str(ROOT / "sample-content/ep01-gongban-duanwen.md")
    first = jobs_mod.enqueue_produce(
        ip_id="demo-reader", manuscript_path=manuscript
    )
    with pytest.raises(job_store.DuplicateActiveJobError) as excinfo:
        jobs_mod.enqueue_produce(ip_id="demo-reader", manuscript_path=manuscript)
    assert excinfo.value.job_id == first["id"]

    # 第一次失败后可重试
    job_store.mark_failed(first["id"], "boom-1")
    second = jobs_mod.enqueue_produce(
        ip_id="demo-reader", manuscript_path=manuscript
    )
    assert second["id"] != first["id"]
    # 多次失败后仍可继续重试
    job_store.mark_failed(second["id"], "boom-2")
    third = jobs_mod.enqueue_produce(
        ip_id="demo-reader", manuscript_path=manuscript
    )
    assert third["id"] != second["id"]

    # running 状态同样阻止重复提交
    claimed = job_store.claim_next()
    assert claimed is not None and claimed["id"] == third["id"]
    with pytest.raises(job_store.DuplicateActiveJobError):
        jobs_mod.enqueue_produce(ip_id="demo-reader", manuscript_path=manuscript)


def test_http_duplicate_active_job_returns_409(db: Path, monkeypatch: pytest.MonkeyPatch):
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    payload = {
        "ip_id": "demo-reader",
        "manuscript_path": "sample-content/ep01-gongban-duanwen.md",
        "tts_provider": "mock",
    }
    with TestClient(app) as client:
        first = client.post("/api/jobs/produce", json=payload)
        assert first.status_code == 200, first.text
        dup = client.post("/api/jobs/produce", json=payload)
        assert dup.status_code == 409
        assert first.json()["job_id"] in dup.json()["detail"]
