from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.pipeline import produce_episode
from app.store import episode_store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "episodes.db"
    monkeypatch.setattr(episode_store, "DB_PATH", db)
    export_root = tmp_path / "exports"
    package = produce_episode(
        ip_id="demo-reader",
        manuscript_path=ROOT / "sample-content/ep01-gongban-duanwen.md",
        export_root=export_root,
        tts_provider="mock",
    )
    assert package.audio_path.is_file()
    return TestClient(app), package


def test_health(client):
    c, _ = client
    res = c.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_list_and_detail(client):
    c, package = client
    res = c.get("/api/episodes")
    assert res.status_code == 200
    episodes = res.json()["episodes"]
    assert any(e["episode_id"] == package.episode_id for e in episodes)

    res = c.get(f"/api/episodes/{package.ip_id}/{package.episode_id}")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "produced"
    assert body["title"]


def test_audio_stream(client):
    c, package = client
    res = c.get(f"/api/episodes/{package.ip_id}/{package.episode_id}/audio")
    assert res.status_code == 200
    assert res.content
    assert "audio" in res.headers.get("content-type", "")


def test_upload_guide(client):
    c, package = client
    res = c.get(f"/api/episodes/{package.ip_id}/{package.episode_id}/upload-guide")
    assert res.status_code == 200
    assert "网易云" in res.text or "AI" in res.text


def test_status_patch(client):
    c, package = client
    res = c.patch(
        f"/api/episodes/{package.ip_id}/{package.episode_id}/status",
        json={"status": "previewed"},
    )
    assert res.status_code == 200
    assert res.json()["episode"]["status"] == "previewed"

    res = c.patch(
        f"/api/episodes/{package.ip_id}/{package.episode_id}/status",
        json={"status": "ready_to_upload"},
    )
    assert res.status_code == 200

    res = c.patch(
        f"/api/episodes/{package.ip_id}/{package.episode_id}/status",
        json={"status": "uploaded"},
    )
    assert res.status_code == 400

    res = c.patch(
        f"/api/episodes/{package.ip_id}/{package.episode_id}/status",
        json={
            "status": "uploaded",
            "platform_url": "https://music.163.com/#/dj?id=1",
        },
    )
    assert res.status_code == 200
    assert res.json()["episode"]["status"] == "uploaded"


def test_rights_check_ok_and_block(client):
    c, _ = client
    ok = c.post(
        "/api/rights/check",
        json={"manuscript_path": str(ROOT / "sample-content/ep01-gongban-duanwen.md")},
    )
    assert ok.status_code == 200
    assert ok.json()["ok"] is True

    bad = c.post(
        "/api/rights/check",
        json={
            "manuscript_path": str(
                ROOT / "sample-content/ep00-blocked-unauthorized.md"
            )
        },
    )
    assert bad.status_code == 200
    assert bad.json()["ok"] is False


def test_statuses_catalog(client):
    c, _ = client
    res = c.get("/api/statuses")
    assert res.status_code == 200
    assert "produced" in res.json()["statuses"]
    assert "previewed" in res.json()["transitions"]["produced"]


def test_compose_text_enqueues(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.store import job_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.main.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("app.main.start_worker", lambda: None)
    monkeypatch.setattr("app.main.stop_worker", lambda **kw: None)

    captured: dict = {}

    def fake_enqueue(**kwargs):
        captured.update(kwargs)
        return job_store.create_job(
            ip_id=kwargs["ip_id"],
            manuscript_path=kwargs["manuscript_path"],
            voice_id=kwargs.get("voice_id"),
            reading_style=kwargs.get("reading_style"),
            default_rights_kind=kwargs.get("default_rights_kind"),
            default_rights_source=kwargs.get("default_rights_source"),
        )

    monkeypatch.setattr("app.main.enqueue_produce", fake_enqueue)

    with TestClient(app) as client:
        res = client.post(
            "/api/compose",
            json={
                "ip_id": "demo-reader",
                "text": "雨停之后，巷口又响起卖豆浆的吆喝。",
                "reading_style": "warm_friend",
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True
        assert body["job_id"]
        path = Path(body["manuscript_path"])
        assert path.is_file()
        raw = path.read_text(encoding="utf-8")
        assert "雨停之后" in raw
        assert "kind: original" in raw
        assert captured["ip_id"] == "demo-reader"


def test_compose_rejects_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.main.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("app.main.start_worker", lambda: None)
    monkeypatch.setattr("app.main.stop_worker", lambda **kw: None)
    with TestClient(app) as client:
        res = client.post(
            "/api/compose",
            json={"ip_id": "demo-reader", "text": "   "},
        )
        assert res.status_code == 422 or res.status_code == 400
