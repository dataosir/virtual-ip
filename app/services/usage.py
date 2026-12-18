"""付费 TTS 的每日字符预算（SQLite 持久化，原子扣减）。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from app import config as app_config
from app.config import ensure_dirs
from app.store import episode_store


class BudgetExceededError(RuntimeError):
    """当日 TTS 字符预算已耗尽。"""


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _limit_for(provider: str) -> int:
    limits = getattr(app_config, "TTS_DAILY_CHAR_LIMITS", {}) or {}
    return max(0, int(limits.get(provider, 0) or 0))


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(episode_store.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tts_usage_daily (
            day TEXT NOT NULL,
            provider TEXT NOT NULL,
            chars INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (day, provider)
        )
        """
    )
    return conn


def consume_budget(provider: str | None, chars: int) -> None:
    """预留当日字符额度；超过预算直接拒绝，避免付费接口无限消耗。"""
    name = (provider or app_config.TTS_PROVIDER or "edge").strip().lower()
    limit = _limit_for(name)
    amount = max(0, int(chars))
    if limit <= 0 or amount <= 0:
        return
    day = _today()
    now = datetime.now(UTC).isoformat()
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT chars FROM tts_usage_daily WHERE day=? AND provider=?",
            (day, name),
        ).fetchone()
        used = int(row["chars"] or 0) if row else 0
        if used + amount > limit:
            conn.rollback()
            raise BudgetExceededError(
                f"TTS 每日字符预算已用尽（provider={name}，已用 {used}/{limit}，"
                f"本次需要 {amount}）"
            )
        conn.execute(
            """
            INSERT INTO tts_usage_daily (day, provider, chars, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(day, provider) DO UPDATE SET
                chars = chars + excluded.chars,
                updated_at = excluded.updated_at
            """,
            (day, name, amount, now),
        )
        conn.commit()


def release_budget(provider: str | None, chars: int) -> None:
    """TTS 失败时退回已预扣额度（不低于 0）。"""
    name = (provider or app_config.TTS_PROVIDER or "edge").strip().lower()
    amount = max(0, int(chars))
    if amount <= 0 or _limit_for(name) <= 0:
        return
    day = _today()
    now = datetime.now(UTC).isoformat()
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT chars FROM tts_usage_daily WHERE day=? AND provider=?",
            (day, name),
        ).fetchone()
        if row is None:
            conn.commit()
            return
        used = max(0, int(row["chars"] or 0) - amount)
        conn.execute(
            """
            UPDATE tts_usage_daily
            SET chars=?, updated_at=?
            WHERE day=? AND provider=?
            """,
            (used, now, day, name),
        )
        conn.commit()


def daily_usage(provider: str | None = None) -> dict[str, int]:
    day = _today()
    with _connect() as conn:
        if provider:
            rows = conn.execute(
                "SELECT provider, chars FROM tts_usage_daily WHERE day=? AND provider=?",
                (day, (provider or "").strip().lower()),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT provider, chars FROM tts_usage_daily WHERE day=?", (day,)
            ).fetchall()
    return {str(r["provider"]): int(r["chars"] or 0) for r in rows}
