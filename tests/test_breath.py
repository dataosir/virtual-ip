"""气口素材与混音（有 ffmpeg 时）。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.services.breath import ensure_breath_asset
from app.services.tts import _ffmpeg_pause_with_breath, _ffmpeg_silence


def test_ensure_breath_asset_creates_wav(tmp_path: Path):
    target = tmp_path / "breath-soft.wav"
    path = ensure_breath_asset(target)
    assert path.is_file()
    assert path.stat().st_size > 500
    # 二次调用不覆盖损坏检测：仍存在
    again = ensure_breath_asset(target)
    assert again == path


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="需要 ffmpeg")
def test_pause_with_breath_writes_mp3(tmp_path: Path):
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    breath = ensure_breath_asset(tmp_path / "b.wav")
    out = tmp_path / "pad.mp3"
    _ffmpeg_pause_with_breath(ffmpeg, out, 700, breath, volume=0.2)
    assert out.is_file()
    assert out.stat().st_size > 200


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="需要 ffmpeg")
def test_silence_fallback(tmp_path: Path):
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    out = tmp_path / "sil.mp3"
    _ffmpeg_silence(ffmpeg, out, 300)
    assert out.is_file()
