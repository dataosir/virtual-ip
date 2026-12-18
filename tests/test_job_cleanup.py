from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def _setup(tmp_path: Path, monkeypatch):
    import app.main as main_mod
    from app import config
    from app.store import episode_store

    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "EXPORT_DIR", tmp_path / "exports")
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    return main_mod


_JOB_SEQ = 0


def _job(book_id: str = "b1") -> dict:
    global _JOB_SEQ
    from app.store import job_store

    _JOB_SEQ += 1
    return job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=f"/tmp/ch-{_JOB_SEQ}.md",
        book_id=book_id,
    )


def test_cleanup_jobs_by_mode_and_scope(tmp_path, monkeypatch):
    main_mod = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    j1 = _job("b1")
    j2 = _job("b1")
    j3 = _job("b2")
    job_store.mark_succeeded(
        j1["id"], episode_id="e1", title="t", audio_path="/tmp/a.mp3",
        export_dir="/tmp/e1", upload_guide_path="",
    )
    job_store.mark_failed(j2["id"], "boom")
    job_store.mark_failed(j3["id"], "boom")

    with TestClient(main_mod.app) as client:
        res = client.post("/api/jobs/cleanup", json={"mode": "failed", "book_id": "b1"})
        assert res.status_code == 200
        assert res.json()["affected"] == 1
        assert job_store.get_job(j2["id"]) is None
        assert job_store.get_job(j1["id"]) is not None
        assert job_store.get_job(j3["id"]) is not None

        res = client.post("/api/jobs/cleanup", json={"mode": "finished"})
        assert res.json()["affected"] == 2
        assert job_store.list_jobs() == []


def test_cancel_queued_jobs_only_touches_queued(tmp_path, monkeypatch):
    main_mod = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    first = _job("b1")
    queued = _job("b1")
    running = job_store.claim_next()
    assert running and running["id"] == first["id"]
    with TestClient(main_mod.app) as client:
        res = client.post("/api/jobs/cleanup", json={"mode": "cancel_queued"})
        assert res.status_code == 200
        assert res.json()["affected"] == 1
    q = job_store.get_job(queued["id"])
    r = job_store.get_job(running["id"])
    assert q["status"] == "failed" and "手动取消" in q["error"]
    assert r["status"] == "running"
