"""按文件名命名 + 批量跳过 + 默认权利。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.batch import enqueue_batch, expected_audio_exists
from app.services.manuscript_loader import load_manuscript
from app.services.pipeline import produce_episode
from app.store import episode_store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    return tmp_path


def test_audio_named_after_source_stem(db: Path, monkeypatch: pytest.MonkeyPatch):
    from app.config import EXPORT_DIR

    export_root = db / "exports"
    monkeypatch.setattr("app.services.pipeline.EXPORT_DIR", export_root)
    monkeypatch.setattr("app.services.batch.EXPORT_DIR", export_root)

    src = db / "ch03-夜雨.md"
    src.write_text(
        "---\nepisode_id: ch03-夜雨\ntitle: 夜雨\nrights:\n  kind: original\n  source: 自撰\n---\n\n夜雨敲窗。\n",
        encoding="utf-8",
    )
    package = produce_episode(
        ip_id="demo-reader",
        manuscript_path=src,
        export_root=export_root,
        tts_provider="mock",
    )
    assert package.audio_path.name.startswith("ch03-夜雨")
    assert package.audio_path.is_file()


def test_default_rights_for_plain_txt(db: Path):
    src = db / "plain.txt"
    src.write_text("只有正文，没有 front matter。\n", encoding="utf-8")
    ms = load_manuscript(src)
    assert ms.rights.kind == "unknown"

    ms2 = load_manuscript(
        src,
        default_rights_kind="original",
        default_rights_source="上传默认",
    )
    assert ms2.rights.kind == "original"
    assert ms2.rights.source == "上传默认"


def test_batch_skips_existing(db: Path, monkeypatch: pytest.MonkeyPatch):
    export_root = db / "exports"
    monkeypatch.setattr("app.services.pipeline.EXPORT_DIR", export_root)
    monkeypatch.setattr("app.services.batch.EXPORT_DIR", export_root)

    chapter = db / "chapters"
    chapter.mkdir()
    f1 = chapter / "ep-a.md"
    f1.write_text(
        "---\nepisode_id: ep-a\ntitle: A\nrights:\n  kind: original\n  source: x\n---\n\n甲。\n",
        encoding="utf-8",
    )
    f2 = chapter / "ep-b.md"
    f2.write_text(
        "---\nepisode_id: ep-b\ntitle: B\nrights:\n  kind: original\n  source: x\n---\n\n乙。\n",
        encoding="utf-8",
    )

    produce_episode(
        ip_id="demo-reader",
        manuscript_path=f1,
        export_root=export_root,
        tts_provider="mock",
    )
    ep, existing = expected_audio_exists(
        ip_id="demo-reader", manuscript_path=f1, export_root=export_root
    )
    assert ep == "ep-a"
    assert existing is not None

    created: list[str] = []

    def fake_enqueue(**kwargs):
        created.append(kwargs["manuscript_path"])
        return {"id": "job-" + str(len(created)), "status": "queued"}

    monkeypatch.setattr("app.services.batch.enqueue_produce", fake_enqueue)
    result = enqueue_batch(
        ip_id="demo-reader",
        manuscript_dir=chapter,
        force=False,
    )
    assert result["skipped_count"] == 1
    assert result["queued_count"] == 1
    assert any("ep-b" in p for p in created)


def test_upload_and_jobs_list(db: Path, monkeypatch: pytest.MonkeyPatch):
    upload_root = db / "uploads"
    monkeypatch.setattr("app.main.UPLOAD_DIR", upload_root)
    monkeypatch.setattr("app.config.UPLOAD_DIR", upload_root)

    def fake_enqueue(**kwargs):
        from app.store import job_store

        return job_store.create_job(
            ip_id=kwargs["ip_id"],
            manuscript_path=kwargs["manuscript_path"],
            tts_provider=kwargs.get("tts_provider"),
            voice_id=kwargs.get("voice_id"),
            default_rights_kind=kwargs.get("default_rights_kind"),
            default_rights_source=kwargs.get("default_rights_source"),
        )

    monkeypatch.setattr("app.services.batch.enqueue_produce", fake_enqueue)
    # 阻止 worker 真正跑 TTS：不启动 / 或 claim 后不跑
    monkeypatch.setattr("app.main.start_worker", lambda: None)
    monkeypatch.setattr("app.main.stop_worker", lambda **kw: None)

    with TestClient(app) as client:
        content = (
            "---\nepisode_id: up1\ntitle: U\nrights:\n  kind: original\n"
            "  source: t\n---\n\nhello.\n"
        ).encode("utf-8")
        res = client.post(
            "/api/uploads",
            data={
                "ip_id": "demo-reader",
                "enqueue": "true",
                "force": "true",
                "default_rights_kind": "original",
                "default_rights_source": "test",
            },
            files=[("files", ("up1.md", content, "text/markdown"))],
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True
        assert body["saved"]

        jobs = client.get("/api/jobs?ip_id=demo-reader").json()
        assert len(jobs["jobs"]) >= 1

        health = client.get("/api/health").json()
        assert "ffmpeg_available" in health
        assert "voices" in health
