from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.models.domain import Manuscript, RightsInfo, RightsKind

_FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


def load_manuscript(path: Path) -> Manuscript:
    if not path.is_file():
        raise FileNotFoundError(f"文稿不存在: {path}")

    text = path.read_text(encoding="utf-8")
    meta: dict = {}
    body = text

    match = _FRONT_MATTER.match(text)
    if match:
        parsed = yaml.safe_load(match.group(1)) or {}
        if isinstance(parsed, dict):
            meta = parsed
        body = match.group(2).strip()
    else:
        body = text.strip()

    rights_raw = meta.get("rights") or {}
    if not isinstance(rights_raw, dict):
        rights_raw = {}

    kind = str(rights_raw.get("kind") or meta.get("rights_kind") or "unknown").strip().lower()
    if kind not in {"original", "public_domain", "licensed", "unauthorized", "unknown"}:
        kind = "unknown"

    episode_id = str(meta.get("episode_id") or path.stem)
    title = str(meta.get("title") or episode_id)

    return Manuscript(
        episode_id=episode_id,
        title=title,
        body=body,
        rights=RightsInfo(
            kind=kind,  # type: ignore[arg-type]
            source=str(rights_raw.get("source") or ""),
            note=str(rights_raw.get("note") or ""),
            license_ref=str(rights_raw.get("license_ref") or ""),
        ),
        category_hint=str(meta.get("category_hint") or "美文读物"),
        path=path,
    )
