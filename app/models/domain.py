from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


RightsKind = Literal["original", "public_domain", "licensed", "unauthorized", "unknown"]
VoiceScheme = Literal["synthetic_original", "clone_self", "clone_other"]
EpisodeStatus = Literal[
    "draft",
    "produced",
    "previewed",
    "ready_to_upload",
    "uploaded",
    "rejected",
]

EPISODE_STATUSES: tuple[EpisodeStatus, ...] = (
    "draft",
    "produced",
    "previewed",
    "ready_to_upload",
    "uploaded",
    "rejected",
)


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
    # ips/*.yaml 的 prosody: 原样 dict，由 expressiveness.resolve_prosody 解析
    prosody: dict = field(default_factory=dict)
    # CosyVoice 等：自有参考干声路径（相对仓库根）；非克隆明星
    voice_ref: str = ""
    # 自然语言朗读指令；空则用预设 / COSYVOICE_INSTRUCT
    tts_instruct: str = ""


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
    status: EpisodeStatus = "produced"
    platform_url: str = ""
    duration_hint_sec: float | None = None
    created_at: str = ""
    updated_at: str = ""
