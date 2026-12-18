from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def _markdown_book() -> bytes:
    return (
        "# 夜雨集\n\n"
        "## 第一章 夜雨\n\n夜雨敲窗，巷口的灯忽明忽暗。\n\n"
        "## 第二章 清晨\n\n清晨的雾气还没散去。\n"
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


def test_delete_book_removes_files_jobs_and_exports(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir
    from app.store import job_store

    ch = meta["chapters"][0]
    job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch["manuscript_path"],
        book_id=meta["book_id"],
    )
    export_dir = config.EXPORT_DIR / "demo-reader" / ch["episode_id"]
    export_dir.mkdir(parents=True)
    audio = export_dir / f"{Path(ch['manuscript_path']).stem}.mp3"
    audio.write_bytes(b"ID3audio")
    job_store.mark_succeeded(
        job["id"],
        episode_id=ch["episode_id"],
        title=ch["title"],
        audio_path=str(audio),
        export_dir=str(export_dir),
        upload_guide_path="",
    )
    book_dir = _book_dir("demo-reader", meta["book_id"])
    assert book_dir.is_dir()

    with TestClient(main_mod.app) as client:
        res = client.delete(f"/api/books/demo-reader/{meta['book_id']}")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ok"] is True
        assert data["removed_jobs"] == 1
        assert data["removed_export_dirs"] == 1
        assert client.get(f"/api/books/demo-reader/{meta['book_id']}").status_code == 404
        assert client.get("/api/books?ip_id=demo-reader").json()["books"] == []

    assert not book_dir.exists()
    assert not export_dir.exists()
    assert job_store.list_jobs(ip_id="demo-reader", book_id=meta["book_id"]) == []


def test_delete_book_rejects_when_job_active(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir
    from app.store import job_store

    ch = meta["chapters"][0]
    job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch["manuscript_path"],
        book_id=meta["book_id"],
    )
    book_dir = _book_dir("demo-reader", meta["book_id"])
    with TestClient(main_mod.app) as client:
        res = client.delete(f"/api/books/demo-reader/{meta['book_id']}")
        assert res.status_code == 409
        assert "排队或合成" in res.json()["detail"]
    assert book_dir.is_dir()
    assert len(job_store.list_jobs(ip_id="demo-reader", book_id=meta["book_id"])) == 1


def test_delete_book_keeps_export_shared_with_other_book(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import save_book
    from app.store import job_store

    other = save_book(
        _markdown_book(),
        "夜雨集-副本.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    shared_export = config.EXPORT_DIR / "demo-reader" / meta["chapters"][0]["episode_id"]
    shared_export.mkdir(parents=True)
    (shared_export / "keep.mp3").write_bytes(b"ID3other")
    # 另一本书拥有同名章节导出目录时不应被删除
    for ch in other["chapters"]:
        if ch["episode_id"] == meta["chapters"][0]["episode_id"]:
            break
    with TestClient(main_mod.app) as client:
        res = client.delete(f"/api/books/demo-reader/{meta['book_id']}")
        assert res.status_code == 200, res.text
    assert shared_export.is_dir()
    assert (shared_export / "keep.mp3").is_file()
    assert job_store.list_jobs(ip_id="demo-reader", book_id=meta["book_id"]) == []
