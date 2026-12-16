from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


RightsKind = Literal["original", "public_domain", "licensed", "unauthorized", "unknown"]
VoiceScheme = Literal["synthetic_original", "clone_self", "clone_other"]


@dataclass
class RightsInfo:
    kind: RightsKind
    source: str = ""
    note: str = ""
    license_ref: str = ""


@dataclass
class IpProfile:
    id: str
    display_name: str
    persona: str
    voice_scheme: VoiceScheme
    voice_id: str
    taboos: list[str] = field(default_factory=list)
    visual_anchor: str = ""
    disclosure_line: str = ""


@dataclass
class Manuscript:
    episode_id: str
    title: str
    body: str
    rights: RightsInfo
    category_hint: str = "美文读物"  # 网易云播客分类建议
    path: Path | None = None


@dataclass
class EpisodePackage:
    ip_id: str
    episode_id: str
    title: str
    export_dir: Path
    audio_path: Path
    meta_path: Path
    upload_guide_path: Path
    disclosure: str
    rights_kind: str
    voice_id: str
    duration_hint_sec: float | None = None
