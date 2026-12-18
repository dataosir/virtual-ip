from __future__ import annotations

from pathlib import Path

import yaml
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
    return main_mod, meta


def _front_matter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    raw = text.split("---\n", 2)[1]
    return yaml.safe_load(raw)


def test_update_book_title_chapters_and_order(tmp_path, monkeypatch):
    main_mod, meta = _setup(tmp_path, monkeypatch)
    original = meta["chapters"]
    assert len(original) == 2
    bodies = {
        ch["episode_id"]: Path(ch["manuscript_path"]).read_text(encoding="utf-8").split("---\n", 2)[2]
        for ch in original
    }
    payload = {
        "title": "  新书名 夜雨  ",
        "chapters": [
            {"episode_id": original[1]["episode_id"], "title": "第一章 清晨（改）"},
            {"episode_id": original[0]["episode_id"], "title": "第二章 夜雨（改）"},
        ],
    }
    with TestClient(main_mod.app) as client:
        res = client.patch(
            f"/api/books/demo-reader/{meta['book_id']}", json=payload
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ok"] is True
        book = data["book"]
        assert book["title"] == "新书名 夜雨"
        assert [ch["episode_id"] for ch in book["chapters"]] == [
            original[1]["episode_id"],
            original[0]["episode_id"],
        ]
        assert [ch["index"] for ch in book["chapters"]] == [1, 2]
        assert [ch["title"] for ch in book["chapters"]] == [
            "第一章 清晨（改）",
            "第二章 夜雨（改）",
        ]
        listed = client.get("/api/books?ip_id=demo-reader").json()["books"]
        assert listed[0]["title"] == "新书名 夜雨"

    for ep, idx, title in [
        (original[1]["episode_id"], 1, "第一章 清晨（改）"),
        (original[0]["episode_id"], 2, "第二章 夜雨（改）"),
    ]:
        ch = next(c for c in original if c["episode_id"] == ep)
        path = Path(ch["manuscript_path"])
        fm = _front_matter(path)
        assert fm["title"] == title
        assert fm["chapter_index"] == idx
        assert fm["episode_id"] == ep
        # 正文保持不变
        assert path.read_text(encoding="utf-8").split("---\n", 2)[2] == bodies[ep]


def test_update_book_title_only_keeps_chapter_order(tmp_path, monkeypatch):
    main_mod, meta = _setup(tmp_path, monkeypatch)
    original_titles = [ch["title"] for ch in meta["chapters"]]
    with TestClient(main_mod.app) as client:
        res = client.patch(
            f"/api/books/demo-reader/{meta['book_id']}",
            json={"title": "只改书名"},
        )
        assert res.status_code == 200, res.text
        book = res.json()["book"]
        assert book["title"] == "只改书名"
        assert [ch["title"] for ch in book["chapters"]] == original_titles
        assert [ch["episode_id"] for ch in book["chapters"]] == [
            ch["episode_id"] for ch in meta["chapters"]
        ]


def test_update_book_validation_errors(tmp_path, monkeypatch):
    main_mod, meta = _setup(tmp_path, monkeypatch)
    first, second = meta["chapters"]
    url = f"/api/books/demo-reader/{meta['book_id']}"
    with TestClient(main_mod.app) as client:
        assert client.patch(url, json={"title": "   "}).status_code == 400
        assert (
            client.patch(
                url,
                json={
                    "chapters": [
                        {"episode_id": first["episode_id"], "title": "重复"},
                        {"episode_id": first["episode_id"], "title": "重复2"},
                    ]
                },
            ).status_code
            == 400
        )
        # 遗漏章节
        assert (
            client.patch(
                url,
                json={
                    "chapters": [
                        {"episode_id": first["episode_id"], "title": "仅一章"}
                    ]
                },
            ).status_code
            == 400
        )
        # 未知章节
        assert (
            client.patch(
                url,
                json={
                    "chapters": [
                        {"episode_id": first["episode_id"], "title": "一"},
                        {"episode_id": second["episode_id"], "title": "二"},
                        {"episode_id": "不存在", "title": "三"},
                    ]
                },
            ).status_code
            == 400
        )
        # 空章节名
        assert (
            client.patch(
                url,
                json={
                    "chapters": [
                        {"episode_id": first["episode_id"], "title": " "},
                        {"episode_id": second["episode_id"], "title": "二"},
                    ]
                },
            ).status_code
            == 400
        )
        assert (
            client.patch(
                "/api/books/demo-reader/not-exist", json={"title": "x"}
            ).status_code
            == 404
        )
    # 失败请求不应修改数据
    with TestClient(main_mod.app) as client:
        book = client.get(url).json()
        assert book["title"] == meta["title"]
        assert [ch["title"] for ch in book["chapters"]] == [
            ch["title"] for ch in meta["chapters"]
        ]
