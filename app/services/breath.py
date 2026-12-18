"""自有气口素材：程序生成的轻噪声呼吸垫，非真人采样。"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from app.config import BASE_DIR, ensure_dirs

# 约 380ms @ 24kHz mono — 与 edge 切段静音采样率对齐，适配句间停顿
_SAMPLE_RATE = 24000
_DURATION_SEC = 0.38
_DEFAULT_ASSET = BASE_DIR / "assets" / "breath-natural.wav"


def default_breath_path() -> Path:
    return _DEFAULT_ASSET


def ensure_breath_asset(path: Path | None = None) -> Path:
    """若不存在则生成自有轻气口 WAV（版权干净）。"""
    target = path or _DEFAULT_ASSET
    if target.is_file() and target.stat().st_size > 100:
        return target
    ensure_dirs()
    target.parent.mkdir(parents=True, exist_ok=True)
    _write_soft_breath_wav(target)
    return target


def _write_soft_breath_wav(path: Path) -> None:
    """生成自然吸气感气口：气流低频 + 一点气声高频，快吸慢收包络。"""
    n = int(_SAMPLE_RATE * _DURATION_SEC)
    frames = bytearray()
    # 伪随机但确定性（不引入 random 抖动导致难测）
    seed = 1_234_567
    prev_low = 0.0
    prev_noise = 0.0
    for i in range(n):
        seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
        noise = (seed / 0x7FFFFFFF) * 2.0 - 1.0
        # 低频气流主体
        low = 0.88 * prev_low + 0.12 * noise
        prev_low = low
        # 轻微高频气声，避免呼吸过于闷
        air = noise - prev_noise
        prev_noise = noise
        filtered = low * 0.8 + air * 0.12
        t = i / max(1, n - 1)
        # 吸气快起（约 20% 处达峰），随后自然衰减收尾
        peak = 0.22
        if t < peak:
            envelope = math.sin(0.5 * math.pi * (t / peak)) ** 1.2
        else:
            envelope = max(0.0, 1.0 - (t - peak) / (1.0 - peak)) ** 1.6
        sample = int(max(-1.0, min(1.0, filtered * envelope * 0.42)) * 32767)
        frames.extend(struct.pack("<h", sample))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SAMPLE_RATE)
        wf.writeframes(bytes(frames))
