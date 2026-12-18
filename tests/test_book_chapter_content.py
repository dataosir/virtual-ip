from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def _book_md() -> bytes:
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
        _book_md(),
        "夜雨集.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    return main_mod, config, meta


def _url(meta: dict, episode_id: str) -> str:
    return f"/api/books/demo-reader/{meta['book_id']}/chapters/{episode_id}"


def test_get_and_update_chapter_content(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    ch = meta["chapters"][0]
    path = Path(ch["manuscript_path"])
    with TestClient(main_mod.app) as client:
        res = client.get(_url(meta, ch["episode_id"]))
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["content"] == "夜雨敲窗，巷口的灯忽明忽暗。"
        assert data["title"] == "第一章 夜雨"

        new_text = "第一段微调。\r\n\r\n第二段，增加细节。"
        res = client.put(
            _url(meta, ch["episode_id"]), json={"content": new_text}
        )
        assert res.status_code == 200, res.text
        saved = res.json()
        assert saved["ok"] is True
        assert saved["chars"] == len("第一段微调。\n\n第二段，增加细节。")
        assert saved["chapter"]["chars"] == saved["chars"]
        assert saved["chapter"]["episode_id"] == ch["episode_id"]
        assert saved["book"]["chapters"][0]["chars"] == saved["chars"]

        got = client.get(_url(meta, ch["episode_id"])).json()
        assert got["content"] == "第一段微调。\n\n第二段，增加细节。"

    text = path.read_text(encoding="utf-8")
    assert "title: \"第一章 夜雨\"" in text
    assert "kind: public_domain" in text
    assert "episode_id: \"ch-001\"" in text or f"episode_id: \"{ch['episode_id']}\"" in text
    body = text.split("---\n", 2)[2]
    assert body.strip() == "第一段微调。\n\n第二段，增加细节。"


def test_chapter_content_edit_blocked_when_job_active(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    ch = meta["chapters"][0]
    job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch["manuscript_path"],
        book_id=meta["book_id"],
    )
    path = Path(ch["manuscript_path"])
    before = path.read_text(encoding="utf-8")
    with TestClient(main_mod.app) as client:
        res = client.put(
            _url(meta, ch["episode_id"]), json={"content": "排队中不应写入"}
        )
        assert res.status_code == 409
        assert "排队或合成" in res.json()["detail"]
    assert path.read_text(encoding="utf-8") == before


def test_chapter_content_validation_and_audio_link_preserved(tmp_path, monkeypatch):
    main_mod, config, meta = _setup(tmp_path, monkeypatch)
    from app.store import job_store

    ch = meta["chapters"][0]
    export_dir = config.EXPORT_DIR / "demo-reader" / ch["episode_id"]
    export_dir.mkdir(parents=True)
    audio = export_dir / f"{Path(ch['manuscript_path']).stem}.mp3"
    audio.write_bytes(b"ID3audio")
    job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=ch["manuscript_path"],
        book_id=meta["book_id"],
    )
    job_store.mark_succeeded(
        job["id"],
        episode_id=ch["episode_id"],
        title=ch["title"],
        audio_path=str(audio),
        export_dir=str(export_dir),
        upload_guide_path="",
    )

    with TestClient(main_mod.app) as client:
        assert client.put(_url(meta, ch["episode_id"]), json={"content": "  "}).status_code == 400
        assert client.put(_url(meta, ch["episode_id"]), json={"content": "a\x00b"}).status_code == 400
        assert (
            client.get(_url(meta, "no-such-chapter")).status_code == 404
        )
        assert (
            client.get("/api/books/demo-reader/nope/chapters/x").status_code
            == 404
        )

        res = client.put(
            _url(meta, ch["episode_id"]), json={"content": "微调后的正文。"}
        )
        assert res.status_code == 200, res.text
        chapter = res.json()["chapter"]
        assert chapter["status"] == "succeeded"
        assert chapter["audio_path"] == str(audio)
        assert chapter["episode_id"] == ch["episode_id"]
