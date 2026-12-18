from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import jobs as jobs_mod
from app.store import episode_store, job_store


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import app.main as main_mod

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)


def test_trace_id_header_generated_and_propagated(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        generated = res.headers.get("X-Trace-Id")
        assert generated and len(generated) >= 16

        custom = client.get("/api/health", headers={"X-Trace-Id": "req-abc_123"})
        assert custom.headers.get("X-Trace-Id") == "req-abc_123"

        request_id = client.get("/api/health", headers={"X-Request-Id": "upstream-42"})
        assert request_id.headers.get("X-Trace-Id") == "upstream-42"

        bad = client.get("/api/health", headers={"X-Trace-Id": "bad id!!"})
        assert bad.headers.get("X-Trace-Id") != "bad id!!"
        assert bad.headers.get("X-Trace-Id")

        missing = client.get("/api/not-exist", headers={"X-Trace-Id": "err-trace-1"})
        assert missing.status_code == 404
        assert missing.headers.get("X-Trace-Id") == "err-trace-1"
        body = missing.json()
        assert body["trace_id"] == "err-trace-1"
        assert body["detail"]


def test_job_records_request_trace_id(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        res = client.post(
            "/api/jobs/produce",
            headers={"X-Trace-Id": "job-trace-9"},
            json={
                "ip_id": "demo-reader",
                "manuscript_path": "sample-content/ep01-gongban-duanwen.md",
                "tts_provider": "mock",
            },
        )
        assert res.status_code == 200, res.text
        job_id = res.json()["job_id"]
        assert res.json()["trace_id"] == "job-trace-9"
        detail = client.get(f"/api/jobs/{job_id}").json()
        assert detail["trace_id"] == "job-trace-9"
        assert detail["retry_count"] == 0
        assert detail["max_retries"] == 3
        assert detail["next_retry_at"] == ""


def test_retry_delay_is_randomized_and_bounded(monkeypatch):
    monkeypatch.setattr(jobs_mod, "JOB_RETRY_BASE_SECONDS", 15.0)
    monkeypatch.setattr(jobs_mod, "JOB_RETRY_MAX_SECONDS", 300.0)
    first = jobs_mod._retry_delay_seconds(1)
    second = jobs_mod._retry_delay_seconds(1)
    assert 15.0 <= first <= 30.0
    assert 15.0 <= second <= 30.0
    assert first != second or len({jobs_mod._retry_delay_seconds(1) for _ in range(8)}) > 1
    assert 30.0 <= jobs_mod._retry_delay_seconds(2) <= 60.0
    assert 60.0 <= jobs_mod._retry_delay_seconds(3) <= 120.0
    # 上限封顶
    assert jobs_mod._retry_delay_seconds(10) <= 300.0


def test_retry_is_delayed_until_next_retry_at(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(jobs_mod, "JOB_RETRY_BASE_SECONDS", 30.0)
    monkeypatch.setattr(jobs_mod, "JOB_RETRY_MAX_SECONDS", 60.0)

    def boom(**kwargs):
        raise RuntimeError("edge timeout")

    monkeypatch.setattr(jobs_mod, "produce_episode", boom)
    job = jobs_mod.enqueue_produce(
        ip_id="demo-reader",
        manuscript_path="sample-content/ep01-gongban-duanwen.md",
    )
    claimed = job_store.claim_next()
    assert claimed is not None
    jobs_mod._run_job(claimed)
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "queued"
    assert row["retry_count"] == 1
    assert row["next_retry_at"]
    assert "edge timeout" in row["error"]
    assert job_store.claim_next() is None

    # 时间到后可再次领取；不真正等待，直接把 next_retry_at 改到过去
    import sqlite3

    with sqlite3.connect(episode_store.DB_PATH) as conn:
        conn.execute(
            "UPDATE produce_jobs SET next_retry_at='2000-01-01T00:00:00+00:00' WHERE id=?",
            (job["id"],),
        )
        conn.commit()
    again = job_store.claim_next()
    assert again is not None
    assert again["id"] == job["id"]
    assert again["retry_count"] == 1
    assert again["next_retry_at"] == ""


def test_max_retries_zero_fails_immediately(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(jobs_mod, "produce_episode", lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path="sample-content/ep01-gongban-duanwen.md",
        max_retries=0,
    )
    claimed = job_store.claim_next()
    assert claimed is not None
    jobs_mod._run_job(claimed)
    row = job_store.get_job(job["id"])
    assert row is not None
    assert row["status"] == "failed"
    assert row["retry_count"] == 0
