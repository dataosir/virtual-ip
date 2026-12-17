from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DATA_DIR, ensure_dirs
from app.models.domain import EpisodePackage, EpisodeStatus
from app.services.status import StatusError, validate_platform_url, validate_transition

DB_PATH = DATA_DIR / "episodes.db"

_COLUMNS = (
    "ip_id",
    "episode_id",
    "title",
    "export_dir",
    "audio_path",
    "meta_path",
    "upload_guide_path",
    "rights_kind",
    "voice_id",
    "disclosure",
    "status",
    "platform_url",
    "created_at",
    "updated_at",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS episodes (
            ip_id TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            title TEXT NOT NULL,
            export_dir TEXT NOT NULL,
            audio_path TEXT NOT NULL,
            meta_path TEXT NOT NULL DEFAULT '',
            upload_guide_path TEXT NOT NULL DEFAULT '',
            rights_kind TEXT NOT NULL,
            voice_id TEXT NOT NULL,
            disclosure TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'produced',
            platform_url TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (ip_id, episode_id)
        )
        """
    )
    _migrate(conn)
    conn.commit()
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(episodes)").fetchall()
    }
    additions = {
        "meta_path": "TEXT NOT NULL DEFAULT ''",
        "upload_guide_path": "TEXT NOT NULL DEFAULT ''",
        "status": "TEXT NOT NULL DEFAULT 'produced'",
        "platform_url": "TEXT NOT NULL DEFAULT ''",
        "updated_at": "TEXT NOT NULL DEFAULT ''",
    }
    for name, decl in additions.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE episodes ADD COLUMN {name} {decl}")


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = {k: row[k] for k in row.keys()}
    if not data.get("updated_at"):
        data["updated_at"] = data.get("created_at") or ""
    if not data.get("status"):
        data["status"] = "produced"
    return data


def record_episode(package: EpisodePackage) -> None:
    now = _now()
    meta_path = str(package.meta_path) if package.meta_path else ""
    guide_path = str(package.upload_guide_path) if package.upload_guide_path else ""
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO episodes (
                ip_id, episode_id, title, export_dir, audio_path,
                meta_path, upload_guide_path, rights_kind, voice_id, disclosure,
                status, platform_url, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ip_id, episode_id) DO UPDATE SET
                title=excluded.title,
                export_dir=excluded.export_dir,
                audio_path=excluded.audio_path,
                meta_path=excluded.meta_path,
                upload_guide_path=excluded.upload_guide_path,
                rights_kind=excluded.rights_kind,
                voice_id=excluded.voice_id,
                disclosure=excluded.disclosure,
                status='produced',
                platform_url='',
                updated_at=excluded.updated_at
            """,
            (
                package.ip_id,
                package.episode_id,
                package.title,
                str(package.export_dir),
                str(package.audio_path),
                meta_path,
                guide_path,
                package.rights_kind,
                package.voice_id,
                package.disclosure,
                "produced",
                "",
                now,
                now,
            ),
        )
        conn.commit()
    _write_status_sidecar(
        Path(package.export_dir),
        status="produced",
        platform_url="",
        updated_at=now,
    )


def get_episode(ip_id: str, episode_id: str) -> dict[str, Any] | None:
    if not DB_PATH.is_file():
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM episodes WHERE ip_id=? AND episode_id=?",
            (ip_id, episode_id),
        ).fetchone()
    return _row_to_dict(row) if row else None


def list_episodes(
    *,
    ip_id: str | None = None,
    status: EpisodeStatus | None = None,
) -> list[dict[str, Any]]:
    if not DB_PATH.is_file():
        return []
    clauses: list[str] = []
    params: list[str] = []
    if ip_id:
        clauses.append("ip_id=?")
        params.append(ip_id)
    if status:
        clauses.append("status=?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM episodes {where} ORDER BY COALESCE(updated_at, created_at) DESC",
            params,
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def update_status(
    ip_id: str,
    episode_id: str,
    target: EpisodeStatus,
    *,
    platform_url: str | None = None,
) -> dict[str, Any]:
    current = get_episode(ip_id, episode_id)
    if current is None:
        raise LookupError(f"未找到节目 {ip_id}/{episode_id}")

    cur_status = current.get("status") or "produced"
    url = (
        platform_url
        if platform_url is not None
        else (current.get("platform_url") or "")
    )
    validate_transition(cur_status, target, platform_url=url)  # type: ignore[arg-type]
    if target == "uploaded":
        url = validate_platform_url(url)
    else:
        url = (url or "").strip()

    now = _now()
    with _connect() as conn:
        conn.execute(
            """
            UPDATE episodes
            SET status=?, platform_url=?, updated_at=?
            WHERE ip_id=? AND episode_id=?
            """,
            (target, url, now, ip_id, episode_id),
        )
        conn.commit()

    export_dir = Path(current["export_dir"])
    _write_status_sidecar(
        export_dir, status=target, platform_url=url, updated_at=now
    )
    updated = get_episode(ip_id, episode_id)
    if updated is None:
        raise StatusError("状态更新后读取失败")
    return updated


def _write_status_sidecar(
    export_dir: Path,
    *,
    status: str,
    platform_url: str,
    updated_at: str,
) -> None:
    if not export_dir.is_dir():
        return
    payload = {
        "status": status,
        "platform_url": platform_url,
        "updated_at": updated_at,
    }
    (export_dir / "status.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def dump_json(path: Path | None = None) -> Path:
    target = path or (DATA_DIR / "episodes.json")
    target.write_text(
        json.dumps(list_episodes(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
