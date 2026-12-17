from pathlib import Path

import pytest

from app.models.domain import EpisodePackage
from app.services.status import StatusError
from app.store import episode_store


@pytest.fixture()
def store_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "episodes.db"
    monkeypatch.setattr(episode_store, "DB_PATH", db)
    return db


def _package(tmp_path: Path, episode_id: str = "ep01") -> EpisodePackage:
    export = tmp_path / "exports" / "demo-reader" / episode_id
    export.mkdir(parents=True)
    audio = export / "episode.mp3"
    audio.write_bytes(b"ID3")
    meta = export / "meta.json"
    meta.write_text("{}", encoding="utf-8")
    guide = export / "netease-upload.md"
    guide.write_text("# guide", encoding="utf-8")
    return EpisodePackage(
        ip_id="demo-reader",
        episode_id=episode_id,
        title="雨停之后",
        export_dir=export,
        audio_path=audio,
        meta_path=meta,
        upload_guide_path=guide,
        disclosure="AI",
        rights_kind="original",
        voice_id="zh-CN-XiaoxiaoNeural",
        status="produced",
    )


def test_record_and_list(store_db, tmp_path: Path):
    episode_store.record_episode(_package(tmp_path))
    rows = episode_store.list_episodes(ip_id="demo-reader")
    assert len(rows) == 1
    assert rows[0]["status"] == "produced"
    assert (tmp_path / "exports/demo-reader/ep01/status.json").is_file()


def test_status_flow(store_db, tmp_path: Path):
    episode_store.record_episode(_package(tmp_path))
    episode_store.update_status("demo-reader", "ep01", "previewed")
    episode_store.update_status("demo-reader", "ep01", "ready_to_upload")
    row = episode_store.update_status(
        "demo-reader",
        "ep01",
        "uploaded",
        platform_url="https://music.163.com/#/dj?id=42",
    )
    assert row["status"] == "uploaded"
    assert "42" in row["platform_url"]


def test_filter_by_status(store_db, tmp_path: Path):
    episode_store.record_episode(_package(tmp_path, "ep01"))
    episode_store.record_episode(_package(tmp_path, "ep02"))
    episode_store.update_status("demo-reader", "ep02", "previewed")
    assert len(episode_store.list_episodes(status="produced")) == 1
    assert len(episode_store.list_episodes(status="previewed")) == 1


def test_illegal_transition(store_db, tmp_path: Path):
    episode_store.record_episode(_package(tmp_path))
    with pytest.raises(StatusError):
        episode_store.update_status(
            "demo-reader",
            "ep01",
            "uploaded",
            platform_url="https://x",
        )
