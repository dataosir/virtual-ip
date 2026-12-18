from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.models.domain import Manuscript, RightsInfo
from app.security import PathSecurityError, validate_episode_id

_FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_ALLOWED_KIND = frozenset(
    {"original", "public_domain", "licensed", "unauthorized", "unknown"}
)


def load_manuscript(
    path: Path,
    *,
    default_rights_kind: str | None = None,
    default_rights_source: str | None = None,
) -> Manuscript:
    if not path.is_file():
        raise FileNotFoundError("文稿不存在")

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
    if kind not in _ALLOWED_KIND:
        kind = "unknown"

    source = str(rights_raw.get("source") or "")
    # 文稿未声明权利时，允许调用方注入目录/上传默认值
    if kind in {"unknown", ""} and default_rights_kind:
        kind = default_rights_kind.strip().lower()
        if kind not in _ALLOWED_KIND:
            kind = "unknown"
        if not source and default_rights_source:
            source = default_rights_source.strip()

    episode_id = str(meta.get("episode_id") or path.stem)
    try:
        episode_id = validate_episode_id(episode_id)
    except PathSecurityError as exc:
        raise ValueError(str(exc)) from exc
    title = str(meta.get("title") or episode_id)

    return Manuscript(
        episode_id=episode_id,
        title=title,
        body=body,
        rights=RightsInfo(
            kind=kind,  # type: ignore[arg-type]
            source=source,
            note=str(rights_raw.get("note") or ""),
            license_ref=str(rights_raw.get("license_ref") or ""),
        ),
        category_hint=str(meta.get("category_hint") or "美文读物"),
        path=path,
    )
