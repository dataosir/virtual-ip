"""异步 produce 任务存储（与 episodes 同库 SQLite）。"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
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
        "trace_id": "TEXT NOT NULL DEFAULT ''",
        "retry_count": "INTEGER NOT NULL DEFAULT 0",
        "max_retries": "INTEGER NOT NULL DEFAULT 3",
        "next_retry_at": "TEXT NOT NULL DEFAULT ''",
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
    trace_id: str | None = None,
    max_retries: int | None = None,
) -> dict[str, Any]:
    existing = find_active_job(ip_id=ip_id, manuscript_path=manuscript_path)
    if existing is not None:
        raise DuplicateActiveJobError(existing)

    from app.config import JOB_MAX_RETRIES

    job_id = uuid.uuid4().hex
    now = _now()
    retries = JOB_MAX_RETRIES if max_retries is None else max(0, int(max_retries))
    try:
        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO produce_jobs (
                    id, ip_id, manuscript_path, tts_provider, status,
                    voice_id, default_rights_kind, default_rights_source,
                    reading_style, book_id, trace_id, max_retries,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    trace_id or "",
                    retries,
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


def latest_book_id(*, ip_id: str, manuscript_path: str) -> str:
    """从历史任务里找回文稿所属的 book_id（供重试时自动关联）。"""
    if not _db_path().is_file():
        return ""
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT book_id FROM produce_jobs
            WHERE ip_id=? AND manuscript_path=? AND book_id != ''
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (ip_id, manuscript_path),
        ).fetchone()
    return str(row["book_id"]) if row else ""


def link_jobs_to_book(
    *, ip_id: str, book_id: str, manuscript_paths: list[str]
) -> int:
    """把遗漏 book_id 的旧任务补关联到书籍。"""
    if not manuscript_paths or not _db_path().is_file():
        return 0
    now = _now()
    total = 0
    with _connect() as conn:
        for start in range(0, len(manuscript_paths), 400):
            chunk = manuscript_paths[start : start + 400]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                f"""
                UPDATE produce_jobs SET book_id=?, updated_at=?
                WHERE ip_id=? AND (book_id IS NULL OR book_id='')
                  AND manuscript_path IN ({placeholders})
                """,
                (book_id, now, ip_id, *chunk),
            )
            total += int(cur.rowcount)
        conn.commit()
    return total


def get_job(job_id: str) -> dict[str, Any] | None:
    if not _db_path().is_file():
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM produce_jobs WHERE id=?", (job_id,)
        ).fetchone()
    return _row_to_dict(row) if row else None


def _filter_clause(
    *, status: str | None = None, ip_id: str | None = None, book_id: str | None = None
) -> tuple[str, list[Any]]:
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
    return where, params


def list_jobs(
    *,
    status: str | None = None,
    ip_id: str | None = None,
    book_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    if not _db_path().is_file():
        return []
    where, params = _filter_clause(status=status, ip_id=ip_id, book_id=book_id)
    params.extend([max(1, min(limit, 5000)), max(0, int(offset))])
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM produce_jobs
            {where}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def jobs_overview(
    *,
    status: str | None = None,
    ip_id: str | None = None,
    book_id: str | None = None,
) -> dict[str, int]:
    """返回按 IP/书籍范围的状态摘要，以及按 status 过滤后的总数。"""
    result = {
        "queued": 0,
        "running": 0,
        "succeeded": 0,
        "failed": 0,
        "retrying": 0,
        "total": 0,
        "filtered_total": 0,
    }
    if not _db_path().is_file():
        return result
    scope_where, scope_params = _filter_clause(ip_id=ip_id, book_id=book_id)
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT status, COUNT(*) AS n,
                   SUM(CASE WHEN status IN ('queued', 'running')
                             AND retry_count > 0 THEN 1 ELSE 0 END) AS retry_n
            FROM produce_jobs
            {scope_where}
            GROUP BY status
            """,
            scope_params,
        ).fetchall()
        for row in rows:
            st = row["status"]
            n = int(row["n"] or 0)
            result["total"] += n
            if st in result:
                result[st] = n
            result["retrying"] += int(row["retry_n"] or 0)
        full_where, full_params = _filter_clause(
            status=status, ip_id=ip_id, book_id=book_id
        )
        filtered = conn.execute(
            f"SELECT COUNT(*) AS n FROM produce_jobs {full_where}",
            full_params,
        ).fetchone()
        result["filtered_total"] = int(filtered["n"] or 0) if filtered else 0
    return result


def claim_next() -> dict[str, Any] | None:
    """领取最早一条到期的 queued → running；无到期任务返回 None。"""
    now = _now()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT id FROM produce_jobs
            WHERE status='queued'
              AND (next_retry_at='' OR next_retry_at <= ?)
            ORDER BY created_at ASC
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        if row is None:
            return None
        job_id = row["id"]
        cur = conn.execute(
            """
            UPDATE produce_jobs
            SET status='running', started_at=?, updated_at=?, next_retry_at=''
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
                next_retry_at='',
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


def schedule_retry(
    job_id: str, *, error: str, delay_seconds: float
) -> dict[str, Any]:
    """失败后延迟重试：回到 queued 并设置下次可领取时间。"""
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    next_at = (now_dt + timedelta(seconds=max(0.0, delay_seconds))).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            UPDATE produce_jobs SET
                status='queued',
                error=?,
                retry_count=retry_count + 1,
                next_retry_at=?,
                started_at='',
                finished_at='',
                updated_at=?
            WHERE id=?
            """,
            (error[:2000], next_at, now, job_id),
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
                next_retry_at='',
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


def mark_audio_missing_failed(job_id: str, audio_path: str) -> dict[str, Any]:
    """任务标记成功但音频文件实际不存在时，把状态校正为失败。"""
    now = _now()
    tail = f": {audio_path}" if audio_path else ""
    msg = f"音频文件不存在（状态已校正，请重试）{tail}"
    with _connect() as conn:
        conn.execute(
            """
            UPDATE produce_jobs SET
                status='failed',
                error=?,
                episode_id='',
                audio_path='',
                export_dir='',
                upload_guide_path='',
                finished_at=?,
                next_retry_at='',
                updated_at=?
            WHERE id=?
            """,
            (msg, now, now, job_id),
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


def latest_episode_statuses(ip_id: str) -> dict[str, str]:
    """按 episode_id 取每个节目最新一条已关联任务的 status。"""
    if not _db_path().is_file():
        return {}
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT episode_id, status FROM produce_jobs
            WHERE ip_id=? AND episode_id != ''
            ORDER BY created_at DESC, id DESC
            """,
            (ip_id,),
        ).fetchall()
    statuses: dict[str, str] = {}
    for row in rows:
        statuses.setdefault(str(row["episode_id"]), str(row["status"]))
    return statuses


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
