"""迁移期访问鉴权：共享令牌 + 签名会话 Cookie。

统一登录中心落地后，此模块替换为对中心令牌的本地验签/心跳校验；
当前实现不引入用户体系，只保证生产环境接口不再裸露。
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from fastapi import Request
from starlette.responses import JSONResponse

import app.config as app_config
from app.trace import get_trace_id

PUBLIC_API_PATHS = frozenset(
    {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}
)
PROTECTED_DOC_PATHS = frozenset(
    {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
)
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_LOGIN_WINDOW_SECONDS = 300.0
_LOGIN_MAX_ATTEMPTS = 10
_login_failures: dict[str, deque[float]] = defaultdict(deque)
_login_lock = threading.Lock()


def auth_required() -> bool:
    return bool(app_config.API_AUTH_REQUIRED or app_config.API_AUTH_TOKEN)


def token_configured() -> bool:
    return bool(app_config.API_AUTH_TOKEN)


def _constant_eq(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def verify_login_token(token: str) -> bool:
    configured = app_config.API_AUTH_TOKEN
    return bool(configured) and bool(token) and _constant_eq(token, configured)


def _header_token(request: Request) -> str:
    api_key = (request.headers.get("x-api-key") or "").strip()
    if api_key:
        return api_key
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _sign_session(exp: int) -> str:
    msg = str(exp)
    sig = hmac.new(
        app_config.API_AUTH_TOKEN.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{exp}.{sig}"


def make_session_value(now: float | None = None) -> str:
    exp = int((now if now is not None else time.time()) + app_config.API_AUTH_COOKIE_TTL_SECONDS)
    return _sign_session(exp)


def verify_session_value(value: str, now: float | None = None) -> bool:
    token = app_config.API_AUTH_TOKEN
    if not token or not value or "." not in value:
        return False
    raw_exp, _, sig = value.partition(".")
    try:
        exp = int(raw_exp)
    except ValueError:
        return False
    if exp < int(now if now is not None else time.time()):
        return False
    return _constant_eq(sig, _sign_session(exp).partition(".")[2])


def authenticate_request(request: Request) -> tuple[bool, str]:
    token = app_config.API_AUTH_TOKEN
    header = _header_token(request)
    if header:
        return (bool(token) and _constant_eq(header, token), "header")
    if not token:
        return False, ""
    cookie = request.cookies.get(app_config.API_AUTH_COOKIE_NAME) or ""
    if cookie and verify_session_value(cookie):
        return True, "cookie"
    return False, ""


def is_authenticated_request(request: Request) -> bool:
    if not auth_required():
        return True
    ok, _ = authenticate_request(request)
    return ok


def origin_allowed(request: Request) -> bool:
    raw = (request.headers.get("origin") or request.headers.get("referer") or "").strip()
    if not raw:
        return True
    if raw.lower() == "null":
        return False
    parsed = urlsplit(raw)
    origin_host = parsed.netloc.lower()
    request_host = (request.headers.get("host") or "").lower()
    return bool(origin_host and request_host and origin_host == request_host)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def login_allowed(request: Request) -> bool:
    key = _client_key(request)
    now = time.monotonic()
    with _login_lock:
        attempts = _login_failures[key]
        while attempts and now - attempts[0] > _LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        return len(attempts) < _LOGIN_MAX_ATTEMPTS


def record_login_failure(request: Request) -> None:
    key = _client_key(request)
    now = time.monotonic()
    with _login_lock:
        _login_failures[key].append(now)


def clear_login_failures(request: Request) -> None:
    key = _client_key(request)
    with _login_lock:
        _login_failures.pop(key, None)


def reset_login_throttle() -> None:
    with _login_lock:
        _login_failures.clear()


def _protected(path: str) -> bool:
    if path in PUBLIC_API_PATHS:
        return False
    if path == "/api" or path.startswith("/api/"):
        return True
    if path in PROTECTED_DOC_PATHS:
        return bool(app_config.ENABLE_DOCS)
    return False


def auth_error(
    status_code: int,
    detail: str,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    merged = {"X-Trace-Id": get_trace_id()}
    if headers:
        merged.update(headers)
    return JSONResponse(
        status_code=status_code,
        content={"detail": detail, "trace_id": get_trace_id()},
        headers=merged,
    )


async def auth_middleware(request: Request, call_next):
    if not auth_required() or not _protected(request.url.path):
        return await call_next(request)
    if not token_configured():
        return auth_error(503, "服务未配置访问令牌，已拒绝访问")
    ok, method = authenticate_request(request)
    if not ok:
        return auth_error(
            401,
            "未登录或访问令牌无效",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if (
        method == "cookie"
        and request.method.upper() in _MUTATING_METHODS
        and not origin_allowed(request)
    ):
        return auth_error(403, "跨站请求被拒绝")
    return await call_next(request)
