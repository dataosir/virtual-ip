"""迁移期访问鉴权：共享令牌（可选独立管理员令牌）+ 签名会话 Cookie。

统一登录中心落地后，此模块替换为对中心令牌的本地验签/心跳校验；
当前实现不引入用户体系，只保证生产环境接口不再裸露。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from fastapi import Request
from starlette.responses import JSONResponse

import app.config as app_config
from app import ratelimit
from app.trace import get_trace_id

logger = logging.getLogger(__name__)

PUBLIC_API_PATHS = frozenset(
    {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}
)
_PROTECTED_DOC_PATHS = frozenset(
    {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
)
_ADMIN_EXACT_PATHS = frozenset(
    {"/api/qwen/voices/design", "/api/qwen/voices/clone"}
)
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_PLACEHOLDER_TOKENS = frozenset(
    {"change-me", "changeme", "secret", "password", "token", "test", "dev"}
)

_LOGIN_WINDOW_SECONDS = 300.0
_LOGIN_MAX_ATTEMPTS = 10
_login_failures: dict[str, deque[float]] = defaultdict(deque)
_login_lock = threading.Lock()


def auth_required() -> bool:
    return bool(app_config.API_AUTH_REQUIRED or token_configured())


def token_configured() -> bool:
    return bool(
        (app_config.API_AUTH_TOKEN or "").strip()
        or (app_config.API_ADMIN_TOKEN or "").strip()
    )


def validate_security_config() -> None:
    """生产环境启动前强制校验，避免默认弱配置裸奔。"""
    if not app_config.is_production():
        return
    errors: list[str] = []
    token = (app_config.API_AUTH_TOKEN or "").strip()
    admin = (app_config.API_ADMIN_TOKEN or "").strip()
    lowered = token.lower()
    if (
        not token
        or len(token) < 16
        or lowered in _PLACEHOLDER_TOKENS
        or lowered.startswith(("change", "replace", "your-", "test-"))
    ):
        errors.append("API_AUTH_TOKEN 必须是至少 16 位的随机令牌")
    if not app_config.API_AUTH_REQUIRED:
        errors.append("APP_ENV=production 时必须设置 API_AUTH_REQUIRED=1")
    if not app_config.API_AUTH_COOKIE_SECURE:
        errors.append("APP_ENV=production 时必须设置 API_AUTH_COOKIE_SECURE=1")
    if app_config.ENABLE_DOCS:
        errors.append("APP_ENV=production 时应关闭文档：ENABLE_DOCS=0")
    if admin and token and _constant_eq(admin, token):
        errors.append("API_ADMIN_TOKEN 不能与 API_AUTH_TOKEN 相同")
    if not admin:
        logger.warning(
            "未配置 API_ADMIN_TOKEN：管理员与普通操作共用 API_AUTH_TOKEN（建议拆分）"
        )
    if errors:
        raise RuntimeError("生产安全配置校验失败: " + "；".join(errors))


def _constant_eq(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def login_role(token: str) -> str:
    value = (token or "").strip()
    if not value:
        return ""
    operator = (app_config.API_AUTH_TOKEN or "").strip()
    admin = (app_config.API_ADMIN_TOKEN or "").strip()
    if admin and _constant_eq(value, admin):
        return "admin"
    if operator and _constant_eq(value, operator):
        # 未拆分管理员令牌时，兼容旧部署：操作令牌拥有管理员权限
        return "admin" if not admin else "operator"
    return ""


def verify_login_token(token: str) -> bool:
    return bool(login_role(token))


def _header_token(request: Request) -> str:
    api_key = (request.headers.get("x-api-key") or "").strip()
    if api_key:
        return api_key
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _session_secret() -> str:
    return (
        (app_config.API_AUTH_TOKEN or "").strip()
        or (app_config.API_ADMIN_TOKEN or "").strip()
    )


def _sign_session(exp: int, role: str) -> str:
    msg = f"{exp}:{role}"
    sig = hmac.new(
        _session_secret().encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{exp}.{role}.{sig}"


def make_session_value(now: float | None = None, role: str = "admin") -> str:
    exp = int(
        (now if now is not None else time.time())
        + app_config.API_AUTH_COOKIE_TTL_SECONDS
    )
    return _sign_session(exp, role or "admin")


def _verify_session(value: str, now: float | None = None) -> str:
    if not _session_secret() or not value:
        return ""
    parts = value.split(".")
    if len(parts) != 3:
        return ""
    raw_exp, role, sig = parts
    if role not in {"admin", "operator"}:
        return ""
    try:
        exp = int(raw_exp)
    except ValueError:
        return ""
    if exp < int(now if now is not None else time.time()):
        return ""
    expected = _sign_session(exp, role).rpartition(".")[2]
    if not _constant_eq(sig, expected):
        return ""
    return role


def verify_session_value(value: str, now: float | None = None) -> bool:
    return bool(_verify_session(value, now=now))


def authenticate_request_detail(request: Request) -> tuple[bool, str, str]:
    header = _header_token(request)
    if header:
        role = login_role(header)
        return (bool(role), "header" if role else "", role)
    if not token_configured():
        return False, "", ""
    cookie = request.cookies.get(app_config.API_AUTH_COOKIE_NAME) or ""
    if cookie:
        role = _verify_session(cookie)
        if role:
            return True, "cookie", role
    return False, "", ""


def authenticate_request(request: Request) -> tuple[bool, str]:
    ok, method, _ = authenticate_request_detail(request)
    return ok, method


def is_authenticated_request(request: Request) -> bool:
    if not auth_required():
        return True
    ok, _ = authenticate_request(request)
    return ok


def origin_allowed(request: Request) -> bool:
    raw = (request.headers.get("origin") or request.headers.get("referer") or "").strip()
    if not raw:
        return False
    if raw.lower() == "null":
        return False
    parsed = urlsplit(raw)
    origin_host = parsed.netloc.lower()
    request_host = (request.headers.get("host") or "").lower()
    return bool(origin_host and request_host and origin_host == request_host)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rate_limit_key(request: Request) -> str:
    credential = _header_token(request) or request.cookies.get(
        app_config.API_AUTH_COOKIE_NAME
    ) or ""
    base = _client_key(request)
    if not credential:
        return base
    digest = hashlib.sha256(credential.encode("utf-8")).hexdigest()[:12]
    return f"{base}:{digest}"


def _is_admin_path(method: str, path: str) -> bool:
    if path in _ADMIN_EXACT_PATHS:
        return True
    return method.upper() == "DELETE" and path.startswith("/api/qwen/voices/")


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
    if path in _PROTECTED_DOC_PATHS:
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
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API_PATHS:
        allowed, retry_after, rl_headers = ratelimit.check_request(
            _rate_limit_key(request), method=request.method, path=path
        )
        if not allowed:
            headers = {"Retry-After": str(retry_after), **rl_headers}
            return auth_error(429, "请求过于频繁，请稍后再试", headers=headers)

    if not auth_required() or not _protected(path):
        return await call_next(request)
    if not token_configured():
        return auth_error(503, "服务未配置访问令牌，已拒绝访问")
    ok, method, role = authenticate_request_detail(request)
    if not ok:
        return auth_error(
            401,
            "未登录或访问令牌无效",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if _is_admin_path(request.method, path) and role != "admin":
        return auth_error(403, "该操作需要管理员令牌")
    if (
        method == "cookie"
        and request.method.upper() in _MUTATING_METHODS
        and not origin_allowed(request)
    ):
        return auth_error(403, "跨站请求被拒绝")
    request.state.auth_method = method
    request.state.auth_role = role
    return await call_next(request)
