"""进程内滑窗限流（按客户端 + 凭证指纹分桶，无用户体系下的迁移期方案）。"""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque

import app.config as app_config

_WINDOW_SECONDS = 60.0
_buckets: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()

_EXPENSIVE_EXACT = frozenset(
    {
        "/api/produce",
        "/api/uploads",
        "/api/preview",
        "/api/compose",
        "/api/jobs/produce",
        "/api/jobs/produce-batch",
        "/api/books/import",
        "/api/books/split-preview",
        "/api/audio/export.zip",
        "/api/audio/merged.mp3",
        "/api/qwen/voices/design",
        "/api/qwen/voices/clone",
    }
)


def is_expensive_request(method: str, path: str) -> bool:
    method = method.upper()
    if path in _EXPENSIVE_EXACT and method in {"POST", "GET"}:
        return True
    if path.startswith("/api/jobs/produce"):
        return True
    if path.startswith("/api/audio/"):
        return True
    if path.startswith("/api/books/") and path.endswith(
        ("/enqueue", "/retry-failed", "/export.zip")
    ):
        return True
    if path.startswith("/api/episodes/") and path.endswith("/export.zip"):
        return True
    if path.startswith("/api/qwen/voices/") and method == "DELETE":
        return True
    return False


def _hit(bucket_key: str, limit: int, now: float) -> tuple[bool, int, int]:
    """返回 (allowed, retry_after_seconds, remaining)。"""
    if limit <= 0:
        return True, 0, 0
    with _lock:
        timestamps = _buckets[bucket_key]
        cutoff = now - _WINDOW_SECONDS
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()
        if len(timestamps) >= limit:
            retry_after = max(1, int(math.ceil(timestamps[0] + _WINDOW_SECONDS - now)))
            return False, retry_after, 0
        timestamps.append(now)
        return True, 0, limit - len(timestamps)


def check_request(
    key: str, *, method: str, path: str
) -> tuple[bool, int, dict[str, str]]:
    if not app_config.RATE_LIMIT_ENABLED:
        return True, 0, {}
    now = time.monotonic()
    general_limit = int(app_config.RATE_LIMIT_GENERAL_PER_MINUTE)
    allowed, retry_after, remaining = _hit(
        f"general:{key}", general_limit, now
    )
    headers = {
        "X-RateLimit-Limit": str(max(0, general_limit)),
        "X-RateLimit-Remaining": str(max(0, remaining)),
    }
    if not allowed:
        headers["Retry-After"] = str(retry_after)
        return False, retry_after, headers
    if is_expensive_request(method, path):
        expensive_limit = int(app_config.RATE_LIMIT_EXPENSIVE_PER_MINUTE)
        exp_allowed, exp_retry, exp_remaining = _hit(
            f"expensive:{key}", expensive_limit, now
        )
        headers["X-RateLimit-Expensive-Limit"] = str(max(0, expensive_limit))
        headers["X-RateLimit-Expensive-Remaining"] = str(max(0, exp_remaining))
        if not exp_allowed:
            headers["Retry-After"] = str(exp_retry)
            return False, exp_retry, headers
    return True, 0, headers


def reset_rate_limits() -> None:
    with _lock:
        _buckets.clear()
