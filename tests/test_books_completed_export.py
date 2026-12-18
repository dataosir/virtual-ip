from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient


def _book(title: str, tag: str) -> bytes:
    return (
        f"# {title}\n\n"
        f"## 第一章 开始{tag}\n\n{title}第一章正文。\n\n"
        f"## 第二章 结束{tag}\n\n{title}第二章正文。\n"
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
    done = save_book(
        _book("已完成书", "甲"),
        "已完成书.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    pending = save_book(
        _book("待生成书", "乙"),
        "待生成书.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    for ch in done["chapters"]:
        out = config.EXPORT_DIR / done["ip_id"] / ch["episode_id"]
        out.mkdir(parents=True)
        (out / f"{Path(ch['manuscript_path']).stem}.mp3").write_bytes(b"ID3done")
    return main_mod, done, pending


def test_export_completed_books_zip_only_includes_completed(tmp_path, monkeypatch):
    main_mod, done, pending = _setup(tmp_path, monkeypatch)
    with TestClient(main_mod.app) as client:
        res = client.get("/api/books/export.zip?ip_id=demo-reader")
        assert res.status_code == 200, res.text
        assert res.headers["content-type"].startswith("application/zip")
        zf = zipfile.ZipFile(io.BytesIO(res.content))
        names = zf.namelist()
        book_dir = done["title"]
        assert f"{book_dir}/book.json" in names
        assert any(n.startswith(f"{book_dir}/") and n.endswith(".mp3") for n in names)
        assert not any(pending["title"] in n for n in names)
        meta = json.loads(zf.read(f"{book_dir}/book.json").decode("utf-8"))
        assert meta["book_id"] == done["book_id"]


def test_export_completed_books_404_when_none(tmp_path, monkeypatch):
    main_mod, done, pending = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(main_mod, "list_books", lambda ip_id=None: [])
    with TestClient(main_mod.app) as client:
        res = client.get("/api/books/export.zip?ip_id=demo-reader")
    assert res.status_code == 404
