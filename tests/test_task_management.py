from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.store import episode_store, job_store


def _setup(tmp_path: Path, monkeypatch):
    import app.main as main_mod

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)


def _seed_jobs() -> dict[str, str]:
    running = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path="/tmp/b1/running.md",
        book_id="book-1",
        trace_id="trace-running",
    )
    claimed = job_store.claim_next()
    assert claimed is not None and claimed["id"] == running["id"]

    retrying = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path="/tmp/b1/retrying.md",
        book_id="book-1",
        trace_id="trace-retrying",
    )
    job_store.schedule_retry(retrying["id"], error="网络超时", delay_seconds=60)

    queued = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path="/tmp/b2/queued.md",
        book_id="book-2",
        trace_id="trace-queued",
    )
    succeeded = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path="/tmp/b2/ok.md",
        book_id="book-2",
        trace_id="trace-ok",
    )
    job_store.mark_succeeded(
        succeeded["id"],
        episode_id="ch001-ok",
        title="第一章",
        audio_path="/tmp/out.mp3",
        export_dir="/tmp",
        upload_guide_path="/tmp/netease-upload.md",
    )
    failed = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path="/tmp/b1/fail.md",
        book_id="book-1",
        trace_id="trace-fail",
    )
    job_store.mark_failed(failed["id"], "boom")
    other = job_store.create_job(
        ip_id="other-ip",
        manuscript_path="/tmp/b3/other.md",
        book_id="book-3",
        trace_id="trace-other",
    )
    return {
        "running": running["id"],
        "retrying": retrying["id"],
        "queued": queued["id"],
        "succeeded": succeeded["id"],
        "failed": failed["id"],
        "other": other["id"],
    }


def test_tasks_page_and_index_entry(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        page = client.get("/tasks")
        assert page.status_code == 200
        assert "任务管理" in page.text
        assert "全部任务" in page.text
        index = client.get("/")
        assert index.status_code == 200
        assert 'href="/tasks"' in index.text


def test_jobs_api_pagination_filters_and_summary(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    ids = _seed_jobs()
    with TestClient(app) as client:
        full = client.get("/api/jobs", params={"limit": 2, "offset": 1})
        assert full.status_code == 200, full.text
        body = full.json()
        assert body["total"] == 6
        assert body["offset"] == 1
        assert body["limit"] == 2
        assert len(body["jobs"]) == 2
        assert body["summary"] == {
            "queued": 3,
            "running": 1,
            "succeeded": 1,
            "failed": 1,
            "retrying": 1,
            "total": 6,
        }

        # 状态筛选影响分页 total，但摘要仍展示同范围各状态计数
        failed = client.get("/api/jobs", params={"status": "failed"}).json()
        assert failed["total"] == 1
        assert [j["job_id"] for j in failed["jobs"]] == [ids["failed"]]
        assert failed["summary"]["total"] == 6
        assert failed["summary"]["failed"] == 1

        # 书籍 + 状态组合筛选
        queued_b1 = client.get(
            "/api/jobs", params={"book_id": "book-1", "status": "queued"}
        ).json()
        assert queued_b1["total"] == 1
        assert [j["job_id"] for j in queued_b1["jobs"]] == [ids["retrying"]]
        assert queued_b1["summary"] == {
            "queued": 1,
            "running": 1,
            "succeeded": 0,
            "failed": 1,
            "retrying": 1,
            "total": 3,
        }
        job = queued_b1["jobs"][0]
        assert job["trace_id"] == "trace-retrying"
        assert job["retry_count"] == 1
        assert job["next_retry_at"]
        assert job["error"] == "网络超时"

        # IP 维度筛选
        other = client.get("/api/jobs", params={"ip_id": "other-ip"}).json()
        assert other["total"] == 1
        assert other["jobs"][0]["job_id"] == ids["other"]
        assert other["summary"]["total"] == 1

        # 越界分页返回空列表但 total 正确
        beyond = client.get("/api/jobs", params={"limit": 20, "offset": 100}).json()
        assert beyond["total"] == 6
        assert beyond["jobs"] == []
