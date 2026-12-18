from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services import ambient as ambient_mod
from app.services.ambient import _clamp_volume, mix_ambient, normalize_ambient


def test_normalize_ambient_and_volume_bounds() -> None:
    assert normalize_ambient("rain") == "rain"
    assert normalize_ambient("WIND") == "wind"
    assert normalize_ambient("off") == "off"
    assert normalize_ambient("none") == "off"
    with pytest.raises(ValueError):
        normalize_ambient("thunder")
    assert _clamp_volume(0.99) == 0.12
    assert _clamp_volume(0) == 0.01


def _make_voice_mp3(tmp_path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    out = tmp_path / "voice.mp3"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.5",
            "-c:a",
            "libmp3lame",
            str(out),
        ],
        check=True,
        capture_output=True,
    )
    return out


def test_mix_ambient_keeps_duration_and_falls_back(tmp_path: Path, monkeypatch) -> None:
    voice = _make_voice_mp3(tmp_path)
    mixed = mix_ambient(voice, "rain", tmp_path / "rain.mp3")
    assert mixed != voice
    assert mixed.is_file() and mixed.stat().st_size > 0
    probe = shutil.which("ffprobe")
    if probe:
        out = subprocess.run(
            [
                probe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(mixed),
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert abs(float(out) - 1.5) < 0.3
    # 非法或关闭时不改变原音频
    assert mix_ambient(voice, "off", tmp_path / "off.mp3") == voice
    assert not (tmp_path / "off.mp3").exists()
    assert mix_ambient(voice, "unknown", tmp_path / "bad.mp3") == voice
    monkeypatch.setattr(ambient_mod, "TTS_AMBIENT_ENABLED", False)
    assert mix_ambient(voice, "wind", tmp_path / "wind.mp3") == voice


def test_mix_ambient_is_audible_in_silence(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    voice = tmp_path / "silence.mp3"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono:d=2",
            "-c:a",
            "libmp3lame",
            str(voice),
        ],
        check=True,
        capture_output=True,
    )
    mixed = mix_ambient(voice, "rain", tmp_path / "rain.mp3")
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(mixed), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    match = re.search(r"mean_volume: ([-\d.]+) dB", proc.stderr)
    assert match
    mean_db = float(match.group(1))
    # 旧逻辑约 -51dB 几乎不可闻；校准后停顿底噪应在 -40 ~ -25dB 之间
    assert -40.0 < mean_db < -25.0


def test_compose_persists_validated_ambient(tmp_path: Path, monkeypatch) -> None:
    import app.main as main_mod
    from app.store import episode_store, job_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    monkeypatch.setattr(main_mod, "consume_budget", lambda *a, **k: None)

    with TestClient(main_mod.app) as client:
        bad = client.post(
            "/api/compose",
            json={
                "ip_id": "demo-reader",
                "text": "你好，这是测试文本。",
                "ambient": "thunder",
            },
        )
        assert bad.status_code == 400
        ok = client.post(
            "/api/compose",
            json={
                "ip_id": "demo-reader",
                "text": "你好，这是测试文本。",
                "ambient": "wind",
            },
        )
        assert ok.status_code == 200
        job = job_store.get_job(ok.json()["job_id"])
        assert job is not None and job["ambient"] == "wind"
        assert client.post("/api/compose", json={
            "ip_id": "demo-reader",
            "text": "关闭环境音测试。",
            "ambient": "off",
        }).status_code == 200


def test_book_cover_endpoint_and_zip(tmp_path: Path, monkeypatch) -> None:
    import app.main as main_mod
    from app.services.book_import import save_book
    from app.store import episode_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("app.config.EXPORT_DIR", tmp_path / "exports")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)

    book = (
        "我的封面书\n\n第一章 开始\n\n第一章正文内容。\n\n"
        "第二章 继续\n\n第二章正文内容。\n"
    ).encode("utf-8")
    meta = save_book(
        book,
        "封面书.txt",
        ip_id="demo-reader",
        rights_kind="original",
        rights_source="自撰",
    )
    book_dir = Path(meta["book_dir"])
    cover = book_dir / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\nfake-cover-bytes")

    chapter = meta["chapters"][0]
    ep_id = chapter["episode_id"]
    stem = Path(chapter["manuscript_path"]).stem
    out_dir = tmp_path / "exports" / "demo-reader" / ep_id
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.mp3").write_bytes(b"ID3fake-audio")

    with TestClient(main_mod.app) as client:
        listing = client.get("/api/books", params={"ip_id": "demo-reader"}).json()
        item = next(b for b in listing["books"] if b["book_id"] == meta["book_id"])
        assert item["has_cover"] is True
        assert item["cover_url"].endswith("/cover")

        res = client.get(f"/api/books/demo-reader/{meta['book_id']}/cover")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("image/png")
        assert res.content == b"\x89PNG\r\n\x1a\nfake-cover-bytes"

        dl = client.get(
            f"/api/books/demo-reader/{meta['book_id']}/cover", params={"download": "1"}
        )
        assert dl.status_code == 200
        assert "attachment" in dl.headers["content-disposition"]

        z = client.get(f"/api/books/demo-reader/{meta['book_id']}/export.zip")
        assert z.status_code == 200
        import io
        import zipfile

        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            names = zf.namelist()
        assert "cover.png" in names
        assert any(name.endswith(".mp3") for name in names)
