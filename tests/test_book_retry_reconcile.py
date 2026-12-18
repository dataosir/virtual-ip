from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def _markdown_book() -> bytes:
    return (
        "# 夜雨集\n\n"
        "## 第一章 夜雨\n\n夜雨敲窗，巷口的灯忽明忽暗。\n\n"
        "## 第二章 清晨\n\n清晨的雾气还没散去。\n\n"
        "## 第三章 归途\n\n归途很长，但心里很安静。\n"
    ).encode()


def _setup(tmp_path: Path, monkeypatch):
    import app.main as main_mod
    from app import config
    from app.services.book_import import save_book
    from app.store import episode_store

    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "EXPORT_DIR", tmp_path / "exports")
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    meta = save_book(
        _markdown_book(),
        "夜雨集.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    return main_mod, config, meta


def _expected_audio(config, book: dict, chapter: dict) -> Path:
    out = config.EXPORT_DIR / book["ip_id"] / chapter["episode_id"]
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{Path(chapter['manuscript_path']).stem}.mp3"
    path.write_bytes(b"ID3real-audio")
    return path


def test_produce_retry_infers_and_preserves_book_id(tmp_path, monkeypatch):
    main_mod, _, meta = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    ch = meta["chapters"][0]
    old = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch["manuscript_path"],
        book_id=meta["book_id"],
    )
    job_store.mark_failed(old["id"], "网络超时")

    with TestClient(main_mod.app) as client:
        res = client.post(
            "/api/jobs/produce",
            json={
                "ip_id": "demo-reader",
                "manuscript_path": ch["manuscript_path"],
                "tts_provider": "mock",
            },
        )
        assert res.status_code == 200, res.text
        new_job = job_store.get_job(res.json()["job_id"])
        assert new_job["book_id"] == meta["book_id"]

        # 显式传入的 book_id 优先
        job_store.mark_failed(new_job["id"], "又失败")
        explicit = client.post(
            "/api/jobs/produce",
            json={
                "ip_id": "demo-reader",
                "manuscript_path": ch["manuscript_path"],
                "book_id": meta["book_id"],
                "tts_provider": "mock",
            },
        )
        assert explicit.status_code == 200
        assert job_store.get_job(explicit.json()["job_id"])["book_id"] == meta["book_id"]


def test_book_detail_reconciles_status_with_actual_audio(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    ch1, ch2 = meta["chapters"][0], meta["chapters"][1]
    job1 = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch1["manuscript_path"],
        book_id=meta["book_id"],
    )
    missing = config.EXPORT_DIR / "missing.mp3"
    job_store.mark_succeeded(
        job1["id"],
        episode_id=ch1["episode_id"],
        title=ch1["title"],
        audio_path=str(missing),
        export_dir=str(missing.parent),
        upload_guide_path="",
    )
    job2 = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch2["manuscript_path"],
        book_id=meta["book_id"],
    )
    job_store.mark_failed(job2["id"], "timeout")

    with TestClient(main_mod.app) as client:
        detail = client.get(f"/api/books/demo-reader/{meta['book_id']}").json()
        by_index = {c["index"]: c for c in detail["chapters"]}
        assert by_index[1]["status"] == "failed"
        assert by_index[1]["audio_path"] == ""
        assert job_store.get_job(job1["id"])["status"] == "failed"

        # 音频实际存在后，失败的旧任务应校正为成功并关联音频
        audio = _expected_audio(config, meta, ch2)
        detail2 = client.get(f"/api/books/demo-reader/{meta['book_id']}").json()
        ch2_view = next(c for c in detail2["chapters"] if c["index"] == 2)
        assert ch2_view["status"] == "succeeded"
        assert ch2_view["audio_path"] == str(audio)
        repaired = job_store.get_job(job2["id"])
        assert repaired["status"] == "succeeded"
        assert repaired["audio_path"] == str(audio)
        assert detail2["jobs"]["succeeded"] == 1
        assert detail2["jobs"]["failed"] == 1


def test_retry_failed_endpoint_enqueues_only_failed_without_audio(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    ch1, ch2, ch3 = meta["chapters"]
    audio1 = _expected_audio(config, meta, ch1)
    job1 = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch1["manuscript_path"],
        book_id=meta["book_id"],
    )
    job_store.mark_succeeded(
        job1["id"],
        episode_id=ch1["episode_id"],
        title=ch1["title"],
        audio_path=str(audio1),
        export_dir=str(audio1.parent),
        upload_guide_path="",
    )
    for ch in (ch2, ch3):
        job = job_store.create_job(
            ip_id="demo-reader",
            manuscript_path=ch["manuscript_path"],
            book_id=meta["book_id"],
        )
        job_store.mark_failed(job["id"], "edge timeout")
    # 第三章实际已有音频（旧任务状态不一致）
    audio3 = _expected_audio(config, meta, ch3)

    with TestClient(main_mod.app) as client:
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/retry-failed",
            json={"tts_provider": "mock"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["failed_detected"] == 1
        assert body["queued_count"] == 1
        assert body["skipped_count"] == 0
        assert body["reconciled"]["repaired_jobs"] >= 1
        queued_path = body["queued"][0]["manuscript_path"]
        assert queued_path == ch2["manuscript_path"]
        new_job = job_store.get_job(body["queued"][0]["job_id"])
        assert new_job["book_id"] == meta["book_id"]
        assert new_job["status"] == "queued"
        book = body["book"]
        statuses = {c["index"]: c["status"] for c in book["chapters"]}
        assert statuses == {1: "succeeded", 2: "queued", 3: "succeeded"}
        assert book["jobs"]["queued"] == 1
        assert book["jobs"]["failed"] == 0
        assert book["jobs"]["succeeded"] == 2
        ch3_view = next(c for c in book["chapters"] if c["index"] == 3)
        assert ch3_view["audio_path"] == str(audio3)
