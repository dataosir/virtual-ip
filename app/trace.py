"""请求与后台任务共用的 traceId 上下文与日志过滤器。"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import re
import uuid

_trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "trace_id", default=""
)
_SAFE_TRACE_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")


def new_trace_id() -> str:
    return uuid.uuid4().hex


def normalize_trace_id(raw: str | None) -> str:
    value = (raw or "").strip()
    if value and _SAFE_TRACE_RE.match(value):
        return value
    return ""


def get_trace_id() -> str:
    return _trace_id_var.get() or "-"


def set_trace_id(trace_id: str) -> contextvars.Token[str]:
    return _trace_id_var.set(trace_id or new_trace_id())


def reset_trace_id(token: contextvars.Token[str]) -> None:
    _trace_id_var.reset(token)


@contextlib.contextmanager
def trace_context(trace_id: str | None = None):
    tid = normalize_trace_id(trace_id) or new_trace_id()
    token = set_trace_id(tid)
    try:
        yield tid
    finally:
        reset_trace_id(token)


class TraceIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "trace_id"):
            record.trace_id = get_trace_id()
        return True


def install_trace_logging() -> None:
    root = logging.getLogger()
    for handler in root.handlers:
        if not any(isinstance(f, TraceIdFilter) for f in handler.filters):
            handler.addFilter(TraceIdFilter())
