"""异步 produce 任务存储（与 episodes 同库 SQLite）。"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from app.config import ensure_dirs
from app.store import episode_store

JobStatus = Literal["queued", "running", "succeeded", "failed"]
JOB_STATUSES: tuple[str, ...] = ("queued", "running", "succeeded", "failed")


class DuplicateActiveJobError(RuntimeError):
    """同一 IP + 文稿已有排队中/合成中的任务。"""

    def __init__(self, existing: dict[str, Any]):
        self.existing = existing
        self.job_id = str(existing.get("id") or "")
        super().__init__(f"该文稿已有进行中的任务（job_id={self.job_id}），请勿重复提交")


def _db_path():
    return episode_store.DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(_db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS produce_jobs (
            id TEXT PRIMARY KEY,
            ip_id TEXT NOT NULL,
            manuscript_path TEXT NOT NULL,
            tts_provider TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            error TEXT NOT NULL DEFAULT '',
            episode_id TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            audio_path TEXT NOT NULL DEFAULT '',
            export_dir TEXT NOT NULL DEFAULT '',
            upload_guide_path TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            started_at TEXT NOT NULL DEFAULT '',
            finished_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    _migrate(conn)
    try:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_produce_jobs_active
            ON produce_jobs(ip_id, manuscript_path)
            WHERE status IN ('queued', 'running')
            """
        )
    except (sqlite3.IntegrityError, sqlite3.OperationalError):
        # 旧库若已有重复活跃任务，仍由应用层去重兜底
        pass
    conn.commit()
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(produce_jobs)").fetchall()
    }
    additions = {
        "voice_id": "TEXT NOT NULL DEFAULT ''",
        "default_rights_kind": "TEXT NOT NULL DEFAULT ''",
        "default_rights_source": "TEXT NOT NULL DEFAULT ''",
        "reading_style": "TEXT NOT NULL DEFAULT ''",
        "book_id": "TEXT NOT NULL DEFAULT ''",
    }
    for name, decl in additions.items():
        if name in existing:
            continue
        try:
            conn.execute(f"ALTER TABLE produce_jobs ADD COLUMN {name} {decl}")
        except sqlite3.OperationalError as exc:
            # 并发连接可能同时迁移
            if "duplicate column" not in str(exc).lower():
                raise


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}


def create_job(
    *,
    ip_id: str,
    manuscript_path: str,
    tts_provider: str | None = None,
    voice_id: str | None = None,
    default_rights_kind: str | None = None,
    default_rights_source: str | None = None,
    reading_style: str | None = None,
    book_id: str | None = None,
) -> dict[str, Any]:
    existing = find_active_job(ip_id=ip_id, manuscript_path=manuscript_path)
    if existing is not None:
        raise DuplicateActiveJobError(existing)

    job_id = uuid.uuid4().hex
    now = _now()
    try:
        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO produce_jobs (
                    id, ip_id, manuscript_path, tts_provider, status,
                    voice_id, default_rights_kind, default_rights_source,
                    reading_style, book_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    ip_id,
                    manuscript_path,
                    tts_provider or "",
                    voice_id or "",
                    default_rights_kind or "",
                    default_rights_source or "",
                    reading_style or "",
                    book_id or "",
                    now,
                    now,
                ),
            )
            conn.commit()
    except sqlite3.IntegrityError as exc:
        active = find_active_job(ip_id=ip_id, manuscript_path=manuscript_path)
        if active is not None:
            raise DuplicateActiveJobError(active) from exc
        raise
    job = get_job(job_id)
    assert job is not None
    return job


def find_active_job(
    *, ip_id: str, manuscript_path: str
) -> dict[str, Any] | None:
    if not _db_path().is_file():
        return None
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM produce_jobs
            WHERE ip_id=? AND manuscript_path=?
              AND status IN ('queued', 'running')
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (ip_id, manuscript_path),
        ).fetchone()
    return _row_to_dict(row) if row else None


def get_job(job_id: str) -> dict[str, Any] | None:
    if not _db_path().is_file():
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM produce_jobs WHERE id=?", (job_id,)
        ).fetchone()
    return _row_to_dict(row) if row else None


def list_jobs(
    *,
    status: str | None = None,
    ip_id: str | None = None,
    book_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    if not _db_path().is_file():
        return []
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status=?")
        params.append(status)
    if ip_id:
        clauses.append("ip_id=?")
        params.append(ip_id)
    if book_id:
        clauses.append("book_id=?")
        params.append(book_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 500)))
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM produce_jobs
            {where}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def claim_next() -> dict[str, Any] | None:
    """领取最早一条 queued → running；无任务返回 None。"""
    now = _now()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT id FROM produce_jobs
            WHERE status='queued'
            ORDER BY created_at ASC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            return None
        job_id = row["id"]
        cur = conn.execute(
            """
            UPDATE produce_jobs
            SET status='running', started_at=?, updated_at=?
            WHERE id=? AND status='queued'
            """,
            (now, now, job_id),
        )
        conn.commit()
        if cur.rowcount != 1:
            return None
    return get_job(job_id)


def mark_succeeded(
    job_id: str,
    *,
    episode_id: str,
    title: str,
    audio_path: str,
    export_dir: str,
    upload_guide_path: str,
) -> dict[str, Any]:
    now = _now()
    with _connect() as conn:
        conn.execute(
            """
            UPDATE produce_jobs SET
                status='succeeded',
                error='',
                episode_id=?,
                title=?,
                audio_path=?,
                export_dir=?,
                upload_guide_path=?,
                finished_at=?,
                updated_at=?
            WHERE id=?
            """,
            (
                episode_id,
                title,
                audio_path,
                export_dir,
                upload_guide_path,
                now,
                now,
                job_id,
            ),
        )
        conn.commit()
    job = get_job(job_id)
    assert job is not None
    return job


def mark_failed(job_id: str, error: str) -> dict[str, Any]:
    now = _now()
    with _connect() as conn:
        conn.execute(
            """
            UPDATE produce_jobs SET
                status='failed',
                error=?,
                finished_at=?,
                updated_at=?
            WHERE id=?
            """,
            (error[:2000], now, now, job_id),
        )
        conn.commit()
    job = get_job(job_id)
    assert job is not None
    return job


def fail_stale_running(*, older_than_seconds: int = 3600) -> int:
    """把卡死的 running 标为失败（进程重启/崩溃后残留）。"""
    if not _db_path().is_file():
        return 0
    now = _now()
    cutoff = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - max(60, older_than_seconds),
        tz=timezone.utc,
    ).isoformat()
    msg = "任务中断（服务重启或超时残留），请重试"
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE produce_jobs SET
                status='failed',
                error=?,
                finished_at=?,
                updated_at=?
            WHERE status='running'
              AND COALESCE(NULLIF(started_at, ''), updated_at) < ?
            """,
            (msg, now, now, cutoff),
        )
        conn.commit()
        return int(cur.rowcount)


def count_by_status() -> dict[str, int]:
    counts = {s: 0 for s in JOB_STATUSES}
    if not _db_path().is_file():
        return counts
    with _connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM produce_jobs GROUP BY status"
        ).fetchall()
    for row in rows:
        status = row["status"]
        if status in counts:
            counts[status] = int(row["n"])
    return counts
