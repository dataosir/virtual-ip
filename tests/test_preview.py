from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.preview import clip_for_preview
from app.store import episode_store


def test_clip_for_preview_cuts_at_sentence():
    long = "第一句很短。第二句也很短。" + ("后面还有很多字。" * 20)
    clip = clip_for_preview(long, max_chars=40)
    assert len(clip) <= 40 or clip.endswith("。")
    assert "第一句" in clip
    assert clip_for_preview("  ") == ""


def test_clip_strips_markdown_hr():
    assert "---" not in clip_for_preview("开场。\n\n---\n\n正文继续。")


def test_preview_endpoint_returns_audio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.main.start_worker", lambda: None)
    monkeypatch.setattr("app.main.stop_worker", lambda **kw: None)

    def fake_preview_temp_mp3(**kwargs):
        out = tmp_path / "preview.mp3"
        out.write_bytes(b"ID3fake-preview-audio")
        return out

    monkeypatch.setattr("app.main.preview_temp_mp3", fake_preview_temp_mp3)

    with TestClient(app) as client:
        res = client.post(
            "/api/preview",
            json={
                "ip_id": "demo-reader",
                "text": "雨停之后，巷口又响起卖豆浆的吆喝。",
                "reading_style": "gentle_girl",
            },
        )
        assert res.status_code == 200, res.text
        assert "audio" in res.headers.get("content-type", "")
        assert res.content.startswith(b"ID3")


def test_preview_rejects_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.main.start_worker", lambda: None)
    monkeypatch.setattr("app.main.stop_worker", lambda **kw: None)
    with TestClient(app) as client:
        res = client.post(
            "/api/preview",
            json={"ip_id": "demo-reader", "text": "   "},
        )
        assert res.status_code in (400, 422)
