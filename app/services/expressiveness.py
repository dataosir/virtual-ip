"""朗读表现力：预设 + 段级微起伏（edge 无情感 style，只能靠 rate/pitch/停顿逼近）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# 预设：朝「好听、自然的人声朗读」靠拢（edge 无情感 style，靠 rate/pitch/停顿）
READING_PRESETS: dict[str, dict[str, Any]] = {
    "gentle_girl": {
        "label": "甜柔女声",
        "rate": "-8%",
        "pitch": "+5Hz",
        "sentence_pause_ms": 420,
        "paragraph_pause_ms": 820,
        "disclosure_pause_ms": 620,
        "jitter": True,
        "instruct": (
            "用年轻女生温柔、好听的声音慢慢朗读，像贴耳轻声说话，"
            "语气自然有起伏，带一点笑意，不要播音腔，不要机械平读"
        ),
    },
    "warm_friend": {
        "label": "老朋友（偏慢、柔）",
        "rate": "-12%",
        "pitch": "-3Hz",
        "sentence_pause_ms": 480,
        "paragraph_pause_ms": 900,
        "disclosure_pause_ms": 700,
        "jitter": True,
        "instruct": "像一位熟悉的老朋友，温柔缓慢、带着情感把文字念给听者听，自然停顿，不要播音腔",
    },
    "literary": {
        "label": "美文（从容）",
        "rate": "-6%",
        "pitch": "-1Hz",
        "sentence_pause_ms": 420,
        "paragraph_pause_ms": 800,
        "disclosure_pause_ms": 600,
        "jitter": True,
        "instruct": "用从容、清晰的美文朗读语气，节奏舒缓，情感含蓄",
    },
    "neutral": {
        "label": "中性（默认引擎）",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sentence_pause_ms": 380,
        "paragraph_pause_ms": 700,
        "disclosure_pause_ms": 550,
        "jitter": False,
        "instruct": "用自然平稳的语气朗读",
    },
}


@dataclass(frozen=True)
class ProsodyProfile:
    preset: str = "gentle_girl"
    rate: str = "-8%"
    pitch: str = "+5Hz"
    sentence_pause_ms: int = 420
    paragraph_pause_ms: int = 820
    disclosure_pause_ms: int = 620
    jitter: bool = True
    instruct: str = ""


_RATE_RE = re.compile(r"^([+-]?\d+)%$")
_PITCH_RE = re.compile(r"^([+-]?\d+)Hz$", re.IGNORECASE)


def list_presets() -> list[dict[str, str]]:
    return [
        {"id": k, "label": str(v["label"])}
        for k, v in READING_PRESETS.items()
    ]


def resolve_prosody(
    raw: dict[str, Any] | None = None,
    *,
    preset_override: str | None = None,
) -> ProsodyProfile:
    """从 IP YAML `prosody:` 或请求覆盖解析。"""
    data = dict(raw or {})
    preset = (preset_override or str(data.get("preset") or "gentle_girl")).strip()
    if preset not in READING_PRESETS:
        preset = "gentle_girl"
    base = dict(READING_PRESETS[preset])
    # YAML 可覆盖单项
    for key in (
        "rate",
        "pitch",
        "sentence_pause_ms",
        "paragraph_pause_ms",
        "disclosure_pause_ms",
        "jitter",
        "instruct",
    ):
        if key in data and data[key] is not None:
            base[key] = data[key]
    return ProsodyProfile(
        preset=preset,
        rate=str(base["rate"]),
        pitch=str(base["pitch"]),
        sentence_pause_ms=int(base["sentence_pause_ms"]),
        paragraph_pause_ms=int(base["paragraph_pause_ms"]),
        disclosure_pause_ms=int(base["disclosure_pause_ms"]),
        jitter=bool(base["jitter"]),
        instruct=str(base.get("instruct") or ""),
    )


def resolve_instruct(
    *,
    ip_instruct: str = "",
    profile: ProsodyProfile | None = None,
) -> str:
    """优先级：IP tts_instruct → 预设 instruct → 环境默认（由 CosyVoice provider 补）。"""
    if ip_instruct and ip_instruct.strip():
        return ip_instruct.strip()
    if profile and profile.instruct.strip():
        return profile.instruct.strip()
    return ""


def _parse_rate_pct(rate: str) -> int:
    m = _RATE_RE.match((rate or "+0%").strip())
    return int(m.group(1)) if m else 0


def _parse_pitch_hz(pitch: str) -> int:
    m = _PITCH_RE.match((pitch or "+0Hz").strip())
    return int(m.group(1)) if m else 0


def format_rate(pct: int) -> str:
    return f"{pct:+d}%"


def format_pitch(hz: int) -> str:
    return f"{hz:+d}Hz"


def segment_rate_pitch(
    text: str,
    *,
    base_rate: str,
    base_pitch: str,
    index: int,
    jitter: bool,
) -> tuple[str, str]:
    """按标点与轻抖动生成该段 rate/pitch（确定性，便于测试）。"""
    rate_pct = _parse_rate_pct(base_rate)
    pitch_hz = _parse_pitch_hz(base_pitch)
    stripped = text.strip()
    # 句类：问句略抬高；感叹略加快；陈述略压一点
    if stripped.endswith(("？", "?")):
        pitch_hz += 4
        rate_pct -= 2
    elif stripped.endswith(("！", "!")):
        rate_pct += 3
        pitch_hz += 2
    elif stripped.endswith(("…", "——")):
        rate_pct -= 3
        pitch_hz -= 1
    elif stripped.endswith(("。", ".", "；", ";")):
        pitch_hz -= 1

    if jitter:
        # 稳定伪随机：用长度与序号，避免听感完全匀速
        wobble = (len(stripped) * 3 + index * 5) % 7 - 3  # -3..3
        rate_pct += wobble
        pitch_hz += (index % 5) - 2  # -2..2

    # 安全钳制，避免戏感过重或引擎拒参
    rate_pct = max(-30, min(20, rate_pct))
    pitch_hz = max(-20, min(20, pitch_hz))
    return format_rate(rate_pct), format_pitch(pitch_hz)
