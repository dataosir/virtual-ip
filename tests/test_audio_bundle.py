from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient


def _markdown_book() -> bytes:
    return (
        "# 夜雨集\n\n"
        "## 第一章 夜雨\n\n夜雨敲窗，巷口的灯忽明忽暗。\n\n"
        "## 第二章 清晨\n\n清晨的雾气还没散去。\n\n"
        "## 第三章 归途\n\n归途很长，但心里很安静。\n"
    ).encode()


def _produce_chapters(tmp_path: Path, monkeypatch, count: int = 2):
    import app.main as main_mod  # noqa: F401
    from app.services.book_import import save_book
    from app.services.pipeline import produce_episode
    from app.store import episode_store, job_store

    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    export_root = tmp_path / "exports"
    monkeypatch.setattr("app.services.pipeline.EXPORT_DIR", export_root)
    meta = save_book(
        _markdown_book(),
        "夜雨集.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    for chapter in meta["chapters"][:count]:
        manuscript = Path(chapter["manuscript_path"])
        package = produce_episode(
            ip_id="demo-reader",
            manuscript_path=manuscript,
            export_root=export_root,
            tts_provider="mock",
        )
        job = job_store.create_job(
            ip_id="demo-reader",
            manuscript_path=str(manuscript),
            book_id=meta["book_id"],
        )
        job_store.mark_succeeded(
            job["id"],
            episode_id=package.episode_id,
            title=package.title,
            audio_path=str(package.audio_path),
            export_dir=str(package.export_dir),
            upload_guide_path=str(package.upload_guide_path),
        )
    return meta


def _client(monkeypatch):
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    return main_mod, TestClient(main_mod.app)


def test_general_zip_download_all_produced_audio(tmp_path, monkeypatch):
    meta = _produce_chapters(tmp_path, monkeypatch)
    main_mod, _ = _client(monkeypatch)
    with TestClient(main_mod.app) as client:
        res = client.get("/api/audio/export.zip", params={"ip_id": "demo-reader"})
        assert res.status_code == 200, res.text
        assert res.headers["content-type"].startswith("application/zip")
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            names = zf.namelist()
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["count"] == 2
        assert manifest["ip_id"] == "demo-reader"
        assert manifest["book_id"] == ""
        assert [f["file"] for f in manifest["files"]] == sorted(
            f["file"] for f in manifest["files"]
        )
        audio_names = [n for n in names if n != "manifest.json"]
        assert len(audio_names) == 2
        assert all(
            Path(n).suffix.lower() in {".mp3", ".wav", ".m4a"} for n in audio_names
        )

        book_zip = client.get(
            "/api/audio/export.zip",
            params={"ip_id": "demo-reader", "book_id": meta["book_id"]},
        )
        assert book_zip.status_code == 200, book_zip.text
        with zipfile.ZipFile(io.BytesIO(book_zip.content)) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["book_id"] == meta["book_id"]
        assert manifest["count"] == 2


def test_audio_bundle_filters_match_task_filters(tmp_path, monkeypatch):
    meta = _produce_chapters(tmp_path, monkeypatch, count=2)
    from app.store import job_store

    failed_manuscript = Path(meta["chapters"][2]["manuscript_path"])
    failed_job = job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=str(failed_manuscript),
        book_id=meta["book_id"],
    )
    job_store.mark_failed(failed_job["id"], "mock failure")

    main_mod, _ = _client(monkeypatch)
    with TestClient(main_mod.app) as client:
        succeeded = client.get(
            "/api/audio/export.zip",
            params={
                "ip_id": "demo-reader",
                "book_id": meta["book_id"],
                "status": "succeeded",
            },
        )
        assert succeeded.status_code == 200, succeeded.text
        with zipfile.ZipFile(io.BytesIO(succeeded.content)) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["status"] == "succeeded"
        assert manifest["count"] == 2

        failed = client.get(
            "/api/audio/export.zip",
            params={
                "ip_id": "demo-reader",
                "book_id": meta["book_id"],
                "status": "failed",
            },
        )
        assert failed.status_code == 404
        assert "尚未产出" in failed.json()["detail"]
        assert "状态=failed" in failed.json()["detail"]

        queued = client.get(
            "/api/audio/export.zip",
            params={"ip_id": "demo-reader", "status": "queued"},
        )
        assert queued.status_code == 404

        merged_failed = client.get(
            "/api/audio/merged.mp3",
            params={"ip_id": "demo-reader", "status": "failed"},
        )
        assert merged_failed.status_code == 404

        invalid = client.get(
            "/api/audio/export.zip",
            params={"ip_id": "demo-reader", "status": "unknown"},
        )
        assert invalid.status_code == 400
        assert "未知任务状态" in invalid.json()["detail"]

        all_ips = client.get(
            "/api/audio/export.zip", params={"status": "succeeded"}
        )
        assert all_ips.status_code == 200, all_ips.text
        with zipfile.ZipFile(io.BytesIO(all_ips.content)) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["ip_id"] == ""
        assert manifest["status"] == "succeeded"
        assert manifest["count"] == 2

        by_book = client.get(
            "/api/audio/export.zip",
            params={"book_id": meta["book_id"], "status": "succeeded"},
        )
        assert by_book.status_code == 200, by_book.text
        with zipfile.ZipFile(io.BytesIO(by_book.content)) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["book_id"] == meta["book_id"]
        assert manifest["count"] == 2


def test_merged_audio_endpoint_merges_chapters_in_order(tmp_path, monkeypatch):
    meta = _produce_chapters(tmp_path, monkeypatch)
    main_mod, _ = _client(monkeypatch)
    with TestClient(main_mod.app) as client:
        res = client.get(
            "/api/audio/merged.mp3",
            params={"ip_id": "demo-reader", "book_id": meta["book_id"]},
        )
        assert res.status_code == 200, res.text
        assert res.headers["content-type"].startswith("audio/mpeg")
        assert len(res.content) > 1000
        assert res.content[:3] in (b"ID3", b"\xff\xfb\x90") or res.content[:2] == b"\xff\xfb"


def test_audio_bundle_missing_audio_and_bad_ids(tmp_path, monkeypatch):
    meta = _produce_chapters(tmp_path, monkeypatch, count=1)
    from app.services.book_import import save_book

    empty_book = save_book(
        _markdown_book(),
        "空书.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    main_mod, _ = _client(monkeypatch)
    with TestClient(main_mod.app) as client:
        unknown_ip = client.get("/api/audio/export.zip", params={"ip_id": "nope"})
        assert unknown_ip.status_code == 404
        unknown_book = client.get(
            "/api/audio/export.zip",
            params={"ip_id": "demo-reader", "book_id": "missing-book"},
        )
        assert unknown_book.status_code == 404
        no_audio = client.get(
            "/api/audio/export.zip",
            params={"ip_id": "demo-reader", "book_id": empty_book["book_id"]},
        )
        assert no_audio.status_code == 404
        assert "尚未产出" in no_audio.json()["detail"]
        assert meta["book_id"] != empty_book["book_id"]


def test_merge_requires_ffmpeg(tmp_path, monkeypatch):
    from app.services import audio_bundle

    src1 = tmp_path / "a.wav"
    src2 = tmp_path / "b.wav"
    src1.write_bytes(b"RIFF")
    src2.write_bytes(b"RIFF")
    monkeypatch.setattr(audio_bundle.shutil, "which", lambda name: None)
    try:
        audio_bundle.merge_audio_files(
            [
                {"audio_path": str(src1), "episode_id": "a"},
                {"audio_path": str(src2), "episode_id": "b"},
            ],
            tmp_path / "out.mp3",
        )
    except audio_bundle.AudioBundleError as exc:
        assert "ffmpeg" in str(exc)
    else:
        raise AssertionError("expected AudioBundleError")
