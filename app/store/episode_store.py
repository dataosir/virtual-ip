from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.config import DATA_DIR, ensure_dirs
from app.models.domain import EpisodePackage

DB_PATH = DATA_DIR / "episodes.db"


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS episodes (
            ip_id TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            title TEXT NOT NULL,
            export_dir TEXT NOT NULL,
            audio_path TEXT NOT NULL,
            rights_kind TEXT NOT NULL,
            voice_id TEXT NOT NULL,
            disclosure TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (ip_id, episode_id)
        )
        """
    )
    conn.commit()
    return conn


def record_episode(package: EpisodePackage) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO episodes (
                ip_id, episode_id, title, export_dir, audio_path,
                rights_kind, voice_id, disclosure, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ip_id, episode_id) DO UPDATE SET
                title=excluded.title,
                export_dir=excluded.export_dir,
                audio_path=excluded.audio_path,
                rights_kind=excluded.rights_kind,
                voice_id=excluded.voice_id,
                disclosure=excluded.disclosure,
                created_at=excluded.created_at
            """,
            (
                package.ip_id,
                package.episode_id,
                package.title,
                str(package.export_dir),
                str(package.audio_path),
                package.rights_kind,
                package.voice_id,
                package.disclosure,
                now,
            ),
        )
        conn.commit()


def list_episodes() -> list[dict]:
    if not DB_PATH.is_file():
        return []
    with _connect() as conn:
        rows = conn.execute(
            "SELECT ip_id, episode_id, title, export_dir, rights_kind, created_at "
            "FROM episodes ORDER BY created_at DESC"
        ).fetchall()
    return [
        {
            "ip_id": r[0],
            "episode_id": r[1],
            "title": r[2],
            "export_dir": r[3],
            "rights_kind": r[4],
            "created_at": r[5],
        }
        for r in rows
    ]


def dump_json(path: Path | None = None) -> Path:
    target = path or (DATA_DIR / "episodes.json")
    target.write_text(
        json.dumps(list_episodes(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
