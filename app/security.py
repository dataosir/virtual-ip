"""路径/标识符安全校验（防目录穿越与越界读写）。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

_IP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_EPISODE_ID_RE = re.compile(r"^[\w\-\u4e00-\u9fff][\w.\-\u4e00-\u9fff]{0,119}$", re.UNICODE)
_BOOK_ID_RE = re.compile(r"^[\w.\-\u4e00-\u9fff]{1,100}$", re.UNICODE)


class PathSecurityError(ValueError):
    """路径或标识符不符合安全约束。"""


def validate_ip_id(ip_id: str) -> str:
    value = str(ip_id or "").strip()
    if not _IP_ID_RE.match(value):
        raise PathSecurityError("非法 ip_id")
    return value


def validate_episode_id(episode_id: str) -> str:
    value = str(episode_id or "").strip()
    if (
        not value
        or value in {".", ".."}
        or ".." in value
        or value.startswith(".")
        or not _EPISODE_ID_RE.match(value)
    ):
        raise PathSecurityError("非法 episode_id")
    return value


def validate_book_id(book_id: str) -> str:
    value = str(book_id or "").strip()
    if (
        not value
        or value in {".", ".."}
        or ".." in value
        or value.startswith(".")
        or not _BOOK_ID_RE.match(value)
    ):
        raise PathSecurityError("非法 book_id")
    return value


def resolve_path_within(
    raw: str,
    roots: Iterable[Path],
    *,
    base_dir: Path,
) -> Path:
    """把 raw 解析为真实路径并限制在 roots 之内（含符号链接逃逸检查）。"""
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise PathSecurityError("非法路径")
    candidate = Path(raw.strip())
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise PathSecurityError("非法路径") from exc
    for root in roots:
        try:
            root_resolved = Path(root).resolve()
        except OSError:
            continue
        if resolved == root_resolved or resolved.is_relative_to(root_resolved):
            return resolved
    raise PathSecurityError("路径不在允许的目录内")


def manuscript_roots() -> list[Path]:
    import app.config as app_config

    return [
        Path(app_config.SAMPLE_CONTENT_DIR),
        Path(app_config.UPLOAD_DIR),
        *[Path(p) for p in app_config.MANUSCRIPT_EXTRA_ROOTS],
    ]
