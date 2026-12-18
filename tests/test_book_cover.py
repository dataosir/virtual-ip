from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"1" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBP" + b"2" * 64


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
    book = save_book(
        "# 夜雨集\n\n## 第一章 夜雨\n\n夜雨敲窗。\n".encode(),
        "夜雨集.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    return main_mod, book


def _upload(client, book: dict, data: bytes, filename: str, mime: str):
    return client.post(
        f"/api/books/{book['ip_id']}/{book['book_id']}/cover",
        files={"file": (filename, data, mime)},
    )


def test_upload_and_replace_cover(tmp_path, monkeypatch):
    main_mod, book = _setup(tmp_path, monkeypatch)
    with TestClient(main_mod.app) as client:
        res = _upload(client, book, PNG, "cover.png", "image/png")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ok"] is True
        assert data["has_cover"] is True
        assert data["cover_filename"] == "cover.png"
        assert data["cover_version"]
        assert data["book"]["has_cover"] is True

        cover = client.get(f"/api/books/{book['ip_id']}/{book['book_id']}/cover")
        assert cover.status_code == 200
        assert cover.headers["content-type"].startswith("image/png")
        assert cover.content == PNG

        listed = client.get(f"/api/books?ip_id={book['ip_id']}").json()["books"]
        assert listed[0]["has_cover"] is True

        # 更换格式时旧封面应被清理
        res = _upload(client, book, JPEG, "cover.jpg", "image/jpeg")
        assert res.status_code == 200, res.text
        assert res.json()["cover_filename"] == "cover.jpg"
        from app.services.book_import import _book_dir

        book_dir = _book_dir(book["ip_id"], book["book_id"])
        assert not (book_dir / "cover.png").exists()
        assert (book_dir / "cover.jpg").is_file()

        res = _upload(client, book, WEBP, "cover.webp", "image/webp")
        assert res.status_code == 200
        cover = client.get(f"/api/books/{book['ip_id']}/{book['book_id']}/cover")
        assert cover.headers["content-type"].startswith("image/webp")


def test_upload_cover_rejects_invalid_and_missing(tmp_path, monkeypatch):
    main_mod, book = _setup(tmp_path, monkeypatch)
    with TestClient(main_mod.app) as client:
        res = _upload(client, book, b"not-an-image", "cover.gif", "image/gif")
        assert res.status_code == 400
        assert "PNG" in res.json()["detail"]

        res = _upload(client, book, b"", "cover.png", "image/png")
        assert res.status_code == 400

        missing = {"ip_id": "demo-reader", "book_id": "nope"}
        res = _upload(client, missing, PNG, "cover.png", "image/png")
        assert res.status_code == 404
