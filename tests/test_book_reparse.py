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


def _updated_book() -> bytes:
    return (
        "# 夜雨集\n\n"
        "## 第一章 夜雨\n\n夜雨敲窗，巷口的灯忽明忽暗。\n\n"
        "## 第二章 清晨（改）\n\n清晨的雾气还没散去。\n\n"
        "## 第三章 新篇\n\n新的故事从桥头开始。\n"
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


def _audio_for(config, meta, chapter) -> Path:
    out = config.EXPORT_DIR / "demo-reader" / chapter["episode_id"]
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{Path(chapter['manuscript_path']).stem}.mp3"
    path.write_bytes(b"ID3reparse-audio")
    return path


def _succeeded_job(meta, chapter, audio: Path):
    from app.store import job_store

    job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=chapter["manuscript_path"],
        book_id=meta["book_id"],
    )
    job_store.mark_succeeded(
        job["id"],
        episode_id=chapter["episode_id"],
        title=chapter["title"],
        audio_path=str(audio),
        export_dir=str(audio.parent),
        upload_guide_path="",
    )
    return job


def test_save_book_persists_original_source(tmp_path, monkeypatch):
    _, _, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir

    assert meta["source_file"] == "source.md"
    assert meta["source_size"] == len(_markdown_book())
    stored = _book_dir("demo-reader", meta["book_id"]) / "source.md"
    assert stored.read_bytes() == _markdown_book()


def test_preview_reparse_uses_stored_source_without_changes(tmp_path, monkeypatch):
    main_mod, _, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir

    book_json_before = (
        _book_dir("demo-reader", meta["book_id"]) / "book.json"
    ).read_text(encoding="utf-8")
    with TestClient(main_mod.app) as client:
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse/preview"
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ok"] is True
        assert data["source_filename"] == "夜雨集.md"
        assert data["source_from_upload"] is False
        assert data["chapter_count"] == 3
        assert [ch["title"] for ch in data["chapters"]] == [
            "第一章 夜雨",
            "第二章 清晨",
            "第三章 归途",
        ]
    assert (
        _book_dir("demo-reader", meta["book_id"]) / "book.json"
    ).read_text(encoding="utf-8") == book_json_before
    assert not (tmp_path / "uploads" / "reparse-backups").exists()


def test_reparse_upload_replaces_source_and_preserves_unchanged_audio(
    tmp_path, monkeypatch
):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir
    from app.store import job_store

    ch1, ch2, ch3 = meta["chapters"]
    audio1 = _audio_for(config, meta, ch1)
    audio2 = _audio_for(config, meta, ch2)
    job1 = _succeeded_job(meta, ch1, audio1)
    job2 = _succeeded_job(meta, ch2, audio2)
    stale_job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch3["manuscript_path"],
        book_id=meta["book_id"],
    )
    job_store.mark_failed(stale_job["id"], "旧章节失败")
    old_ch3_path = Path(ch3["manuscript_path"])

    with TestClient(main_mod.app) as client:
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse",
            files={"file": ("夜雨集新版.md", _updated_book(), "text/markdown")},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ok"] is True
        assert data["reparsed"] is True
        assert data["source_from_upload"] is True
        assert data["source_filename"] == "夜雨集新版.md"
        assert data["chapter_count"] == 3
        assert data["preserved_chapters"] == 2
        assert data["new_chapters"] == 1
        assert data["removed_chapters"] == 1
        assert data["removed_manuscripts"] == 1
        assert data["removed_jobs"] == 1
        book = data["book"]
        assert [ch["title"] for ch in book["chapters"]] == [
            "第一章 夜雨",
            "第二章 清晨（改）",
            "第三章 新篇",
        ]
        new_ids = [ch["episode_id"] for ch in book["chapters"]]
        assert new_ids[0] == ch1["episode_id"]
        assert new_ids[1] == ch2["episode_id"]
        assert new_ids[2] != ch3["episode_id"]
        assert len(set(new_ids)) == 3

        backup = Path(data["backup_dir"])
        assert backup.is_dir()
        assert (backup / "book.json").is_file()
        assert (backup / Path(ch3["manuscript_path"]).name).is_file()
        assert (backup / "source.md").read_bytes() == _markdown_book()

        book_dir = _book_dir("demo-reader", meta["book_id"])
        assert (book_dir / "source.md").read_bytes() == _updated_book()
        assert (book_dir / "source.md").is_file()
        assert not old_ch3_path.exists()
        assert Path(book["chapters"][2]["manuscript_path"]).is_file()
        assert audio1.read_bytes() == b"ID3reparse-audio"
        assert audio2.read_bytes() == b"ID3reparse-audio"
        assert job_store.get_job(job1["id"])["status"] == "succeeded"
        assert job_store.get_job(job2["id"])["status"] == "succeeded"
        assert job_store.get_job(stale_job["id"]) is None

        detail = client.get(f"/api/books/demo-reader/{meta['book_id']}").json()
        by_index = {ch["index"]: ch for ch in detail["chapters"]}
        assert by_index[1]["status"] == "succeeded"
        assert by_index[2]["status"] == "succeeded"
        assert by_index[3]["status"] == "pending"


def test_reparse_legacy_book_requires_uploaded_source(tmp_path, monkeypatch):
    main_mod, _, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir
    import json

    book_dir = _book_dir("demo-reader", meta["book_id"])
    (book_dir / "source.md").unlink()
    meta_path = book_dir / "book.json"
    raw = json.loads(meta_path.read_text(encoding="utf-8"))
    raw.pop("source_file", None)
    raw.pop("source_size", None)
    meta_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    with TestClient(main_mod.app) as client:
        preview = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse/preview"
        )
        assert preview.status_code == 400
        assert "上传" in preview.json()["detail"]

        with_file = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse/preview",
            files={"file": ("旧书重传.md", _markdown_book(), "text/markdown")},
        )
        assert with_file.status_code == 200, with_file.text
        assert with_file.json()["source_from_upload"] is True


def test_reparse_rejects_active_jobs(tmp_path, monkeypatch):
    main_mod, _, meta = _setup(tmp_path, monkeypatch)
    from app.services.book_import import _book_dir
    from app.store import job_store

    ch = meta["chapters"][0]
    job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch["manuscript_path"],
        book_id=meta["book_id"],
    )
    with TestClient(main_mod.app) as client:
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse/preview"
        )
        assert res.status_code == 200
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse"
        )
        assert res.status_code == 409
        assert "排队或合成" in res.json()["detail"]
    assert not (tmp_path / "uploads" / "reparse-backups").exists()
    assert (_book_dir("demo-reader", meta["book_id"]) / "book.json").is_file()


def test_reparse_quality_block_and_enqueue(tmp_path, monkeypatch):
    main_mod, _, meta = _setup(tmp_path, monkeypatch)
    duplicate = (
        "# 夜雨集\n\n"
        "## 第一章 重复\n\n第一段正文内容足够长一些。\n\n"
        "## 第一章 重复\n\n第二段正文内容完全不同。\n"
    ).encode()
    with TestClient(main_mod.app) as client:
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse",
            files={"file": ("重复章节.md", duplicate, "text/markdown")},
            data={"enqueue": "true"},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["quality_blocked"] is True
        assert data["quality_issue_count"] >= 1
        assert data["enqueue_skipped"] == "quality_blocked"
        assert data["queued_count"] == 0
        assert data["book"]["quality_blocked"] is True


def test_reparse_upload_uses_book_body_limit(tmp_path, monkeypatch):
    main_mod, _, meta = _setup(tmp_path, monkeypatch)
    from app import config

    monkeypatch.setattr(config, "MAX_REQUEST_BODY_BYTES", 128)
    with TestClient(main_mod.app) as client:
        res = client.post(
            f"/api/books/demo-reader/{meta['book_id']}/reparse/preview",
            files={"file": ("夜雨集.md", _markdown_book(), "text/markdown")},
        )
        assert res.status_code == 200, res.text
        assert res.json()["source_from_upload"] is True
