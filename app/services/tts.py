from __future__ import annotations

import asyncio
import logging
import struct
import wave
from pathlib import Path

from app.config import TTS_PROVIDER, TTS_RATE, TTS_VOICE

logger = logging.getLogger(__name__)


async def synthesize_to_file(
    text: str,
    out_path: Path,
    *,
    voice: str | None = None,
    provider: str | None = None,
    rate: str | None = None,
) -> Path:
    provider = (provider or TTS_PROVIDER).lower()
    voice = voice or TTS_VOICE
    rate = rate or TTS_RATE
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if provider == "mock":
        return _write_silent_mp3_placeholder(out_path, text)

    if provider == "edge":
        return await _edge_tts(text, out_path, voice=voice, rate=rate)

    raise ValueError(f"不支持的 TTS_PROVIDER: {provider}")


async def _edge_tts(text: str, out_path: Path, *, voice: str, rate: str) -> Path:
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError("未安装 edge-tts，请 make install") from exc

    # edge-tts 输出 mp3
    if out_path.suffix.lower() != ".mp3":
        out_path = out_path.with_suffix(".mp3")

    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    await communicate.save(str(out_path))
    logger.info("edge-tts saved %s (%s)", out_path, voice)
    return out_path


def _write_silent_mp3_placeholder(out_path: Path, text: str) -> Path:
    """无网络时写一段极短 WAV，后缀改为 .wav，并旁路说明。

    mock 模式用于单测；真正上架请用 edge。
    """
    # 用 wav 占位，避免假 mp3；pipeline 会记录实际路径
    wav_path = out_path.with_suffix(".wav")
    duration_sec = max(1.0, min(3.0, len(text) / 200.0))
    sample_rate = 16000
    n_frames = int(sample_rate * duration_sec)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        silence = struct.pack("<h", 0)
        wf.writeframes(silence * n_frames)
    logger.warning("TTS mock: wrote silent wav %s", wav_path)
    return wav_path


def synthesize_sync(
    text: str,
    out_path: Path,
    *,
    voice: str | None = None,
    provider: str | None = None,
) -> Path:
    return asyncio.run(
        synthesize_to_file(text, out_path, voice=voice, provider=provider)
    )
