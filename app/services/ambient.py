"""程序合成环境白噪音混音（雨/风/海浪/溪流/篝火等；低音量 + 旁链闪避，保证人声始终为主）。"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import (
    FFMPEG_TIMEOUT_SECONDS,
    TTS_AMBIENT_DEFAULT,
    TTS_AMBIENT_ENABLED,
    TTS_AMBIENT_VOLUME,
)

logger = logging.getLogger(__name__)

AMBIENT_TYPES: tuple[str, ...] = (
    "rain",
    "heavy_rain",
    "wind",
    "ocean",
    "stream",
    "fire",
    "white",
)
_MAX_VOLUME = 0.12
_MIN_VOLUME = 0.01
# 生成噪声的 RMS 本身偏低，先按音源校准到约 -20dBFS，再乘此增益映射用户音量配置
_MIX_GAIN = 4.0
_SIDECHAIN_FILTER = "threshold=0.08:ratio=2:attack=25:release=400"

# 各音源末尾 volume 为响度校准（使不同环境音的 RMS 接近，避免雨声偏小/风声偏大）
_NOISE_SOURCE = {
    "rain": "anoisesrc=color=pink:amplitude=0.55:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=900,lowpass=f=7000,volume=6dB",
    "heavy_rain": "anoisesrc=color=pink:amplitude=0.75:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=450,lowpass=f=8500,volume=2dB",
    "wind": "anoisesrc=color=brown:amplitude=0.8:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=60,lowpass=f=550,tremolo=f=0.16:d=0.35",
    "ocean": "anoisesrc=color=brown:amplitude=0.85:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=40,lowpass=f=700,tremolo=f=0.1:d=0.75",
    "stream": "anoisesrc=color=pink:amplitude=0.5:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=900,lowpass=f=6500,tremolo=f=0.7:d=0.18,volume=8dB",
    "fire": "anoisesrc=color=brown:amplitude=0.8:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=40,lowpass=f=420,tremolo=f=2.3:d=0.35",
    "white": "anoisesrc=color=white:amplitude=0.35:sample_rate=44100:duration={dur:.3f},"
    "highpass=f=200,lowpass=f=6000",
}


def normalize_ambient(value: str | None) -> str:
    """空值取默认；返回 rain/wind/off，非法值抛出 ValueError。"""
    raw = (value or "").strip().lower()
    if not raw:
        raw = (TTS_AMBIENT_DEFAULT or "off").strip().lower()
    if raw in {"off", "none", "false", "0"}:
        return "off"
    if raw in AMBIENT_TYPES:
        return raw
    raise ValueError(
        f"不支持的环境音类型: {value}（可选 {' / '.join((*AMBIENT_TYPES, 'off'))}）"
    )


def _clamp_volume(volume: float | None) -> float:
    try:
        value = TTS_AMBIENT_VOLUME if volume is None else float(volume)
    except (TypeError, ValueError):
        value = TTS_AMBIENT_VOLUME
    return max(_MIN_VOLUME, min(_MAX_VOLUME, value))


def _duration_seconds(ffmpeg: str, path: Path) -> float | None:
    probe = shutil.which("ffprobe")
    if not probe:
        return None
    cmd = [
        probe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        out = subprocess.run(
            cmd, check=True, capture_output=True, timeout=15, text=True
        ).stdout.strip()
        value = float(out)
        if value > 0:
            return value
    except Exception:
        logger.debug("ffprobe duration failed for %s", path, exc_info=True)
    return None


def mix_ambient(
    voice_path: Path,
    ambient: str | None,
    out_path: Path | None = None,
    *,
    volume: float | None = None,
) -> Path:
    """在人声下叠加低音量环境音；失败时原样返回人声文件，不影响主流程。"""
    voice_path = Path(voice_path)
    if not TTS_AMBIENT_ENABLED:
        return voice_path
    try:
        kind = normalize_ambient(ambient)
    except ValueError:
        logger.warning("环境音类型非法，跳过混音: %r", ambient)
        return voice_path
    if kind == "off" or not voice_path.is_file():
        return voice_path

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning("未找到 ffmpeg，跳过环境音混音")
        return voice_path
    duration = _duration_seconds(ffmpeg, voice_path)
    if duration is None:
        logger.warning("无法读取音频时长，跳过环境音混音")
        return voice_path

    vol = _clamp_volume(volume) * _MIX_GAIN
    noise_filter = _NOISE_SOURCE[kind].format(dur=max(0.5, duration))
    # 人声保留原样；环境音仅在人声出现时轻度压低（约 3~4dB），避免被完全压没
    filter_complex = (
        "[0:a]aresample=44100,aformat=channel_layouts=mono[voice];"
        f"[1:a]volume={vol:.3f}[amb];"
        f"[amb][voice]sidechaincompress={_SIDECHAIN_FILTER}[ducked];"
        "[voice][ducked]amix=inputs=2:duration=first:dropout_transition=0:"
        "normalize=0[mix]"
    )

    target = Path(out_path) if out_path is not None else voice_path.with_name(
        f"{voice_path.stem}-ambient.mp3"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".mp3", dir=str(target.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    tmp_path.unlink(missing_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(voice_path),
        "-f",
        "lavfi",
        "-i",
        noise_filter,
        "-filter_complex",
        filter_complex,
        "-map",
        "[mix]",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(tmp_path),
    ]
    try:
        subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
        )
        if not tmp_path.is_file() or tmp_path.stat().st_size <= 0:
            raise RuntimeError("环境音混音输出为空")
        os.replace(tmp_path, target)
        return target
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, RuntimeError) as exc:
        tmp_path.unlink(missing_ok=True)
        err = getattr(exc, "stderr", b"") or b""
        if isinstance(err, bytes):
            err = err[:200]
        logger.warning("环境音混音失败，保留纯人声: %s", err or exc)
        return voice_path
