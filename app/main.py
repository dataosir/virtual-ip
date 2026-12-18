from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

import app.config as app_config
from app import __version__
from app.auth import (
    auth_middleware,
    auth_required,
    clear_login_failures,
    is_authenticated_request,
    login_allowed,
    login_role,
    make_session_value,
    record_login_failure,
    token_configured,
    validate_security_config,
)
from app.config import (
    API_AUTH_COOKIE_NAME,
    API_AUTH_COOKIE_SECURE,
    API_AUTH_COOKIE_TTL_SECONDS,
    BASE_DIR,
    ENABLE_DOCS,
    JOB_WORKER_COUNT,
    MAX_UPLOAD_FILES,
    MAX_UPLOAD_TOTAL_BYTES,
    MAX_VOICE_PREVIEW_BYTES,
    QWEN_TTS_VOICE_CHOICES,
    QWEN_VOICE_POLL_INTERVAL_SEC,
    QWEN_VOICE_POLL_TIMEOUT_SEC,
    SAMPLE_CONTENT_DIR,
    TTS_AMBIENT_CHOICES,
    TTS_AMBIENT_ENABLED,
    TTS_BREATH_ENABLED,
    TTS_PROVIDER,
    TTS_VOICE_CHOICES,
    TTS_VOICE_LABELS,
    UPLOAD_DIR,
    VOICE_PREVIEW_DIR,
    ensure_dirs,
)
from app.models.domain import EPISODE_STATUSES, EpisodeStatus
from app.models.schemas import (
    AuthLoginRequest,
    AuthStatusResponse,
    BookEnqueueRequest,
    BookChapterContentRequest,
    BookUpdateRequest,
    ComposeRequest,
    ComposeResponse,
    EpisodeDetail,
    EpisodeListResponse,
    EpisodeSummary,
    HealthResponse,
    JobCleanupRequest,
    JobCounts,
    JobListResponse,
    JobStatusResponse,
    JobSummary,
    PreviewRequest,
    ProduceBatchRequest,
    ProduceBatchResponse,
    ProduceJobAccepted,
    ProduceRequest,
    ProduceResponse,
    QwenVoiceCreateResponse,
    QwenVoiceDesignRequest,
    RightsCheckRequest,
    RightsCheckResponse,
    StatusCatalogResponse,
    StatusUpdateRequest,
    StatusUpdateResponse,
    UploadResponse,
)
from app.security import (
    PathSecurityError,
    manuscript_roots,
    resolve_path_within,
    validate_ip_id,
)
from app.services.audio_bundle import (
    AudioBundleError,
    collect_audio_items,
    merge_audio_files,
    normalize_filter_status,
    write_audio_zip,
)
from app.services.batch import enqueue_batch
from app.services.ambient import normalize_ambient
from app.services.book_import import (
    delete_book,
    BookBusyError,
    BookChapterBusyError,
    MAX_BOOK_BYTES,
    BookImportError,
    book_detail,
    cover_info,
    enqueue_book,
    get_chapter_content,
    infer_book_id,
    list_books,
    load_book,
    preview_reparse,
    quality_issues_block,
    recheck_and_retry_book,
    reparse_book,
    save_book,
    save_cover,
    split_book_bytes,
    update_book,
    update_chapter_content,
)
from app.services.expressiveness import list_presets
from app.services.fs_utils import atomic_write_bytes, atomic_write_text
from app.services.ip_loader import list_ips, load_ip
from app.services.jobs import enqueue_produce, start_worker, stop_worker, worker_count
from app.services.manuscript_loader import load_manuscript
from app.services.pipeline import PipelineError, produce_episode
from app.services.preview import clip_for_preview, preview_temp_mp3
from app.services.qwen_voices import (
    MAX_CLONE_AUDIO_BYTES,
    QwenVoiceError,
    QwenVoiceValidationError,
    audio_bytes_to_data_uri,
    create_clone_voice,
    create_design_voice,
    delete_voice,
    list_voices,
    poll_voice_ready,
    query_voice,
)
from app.services.rights_check import check_rights
from app.services.status import ALLOWED_TRANSITIONS, StatusError
from app.services.tts_providers import list_provider_names, provider_status
from app.services.usage import BudgetExceededError, consume_budget
from app.services.welcome import GUIDE_TEXT
from app.store import job_store
from app.store.episode_store import get_episode, list_episodes, update_status
from app.trace import (
    get_trace_id,
    install_trace_logging,
    new_trace_id,
    normalize_trace_id,
    reset_trace_id,
    set_trace_id,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s [trace=%(trace_id)s]: %(message)s",
)
install_trace_logging()
logger = logging.getLogger(__name__)

_SAFE_NAME = re.compile(r"^[\w.\-\u4e00-\u9fff]+$", re.UNICODE)


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_security_config()
    ensure_dirs()
    start_worker()
    try:
        yield
    finally:
        stop_worker()


app = FastAPI(
    title="virtual-ip",
    description="原创虚拟 IP 内容管线（读书优先 → 网易云导出包）",
    version=__version__,
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

# 先注册鉴权，后注册 trace，使 trace 位于最外层
app.middleware("http")(auth_middleware)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' data: blob:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    ),
}


def _apply_security_headers(response: Response) -> None:
    for key, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)


class _RequestBodyTooLarge(Exception):
    pass


def _body_limit_for_path(path: str) -> int:
    if path == "/api/uploads":
        return max(1024 * 1024, MAX_UPLOAD_TOTAL_BYTES + 8 * 1024 * 1024)
    if path in {"/api/books/import", "/api/books/split-preview"}:
        return MAX_BOOK_BYTES + 2 * 1024 * 1024
    if path.startswith("/api/books/") and path.endswith("/reparse/preview"):
        return MAX_BOOK_BYTES + 2 * 1024 * 1024
    if path.startswith("/api/books/") and path.endswith("/reparse"):
        return MAX_BOOK_BYTES + 2 * 1024 * 1024
    if path.startswith("/api/books/") and path.endswith("/cover"):
        return app_config.MAX_BOOK_COVER_BYTES + 2 * 1024 * 1024
    if path.startswith("/api/books/") and "/chapters/" in path:
        return MAX_BOOK_BYTES + 2 * 1024 * 1024
    return int(app_config.MAX_REQUEST_BODY_BYTES)


@app.middleware("http")
async def request_body_limit_middleware(request: Request, call_next):
    """在 multipart/JSON 解析前设置请求体硬上限，防超大请求打满磁盘/内存。"""
    limit = _body_limit_for_path(request.url.path)
    if limit <= 0:
        return await call_next(request)
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) > limit:
                return JSONResponse(
                    status_code=413,
                    content={
                        "detail": "请求体超过大小上限",
                        "trace_id": get_trace_id(),
                    },
                    headers={"X-Trace-Id": get_trace_id()},
                )
        except ValueError:
            pass
    received = 0
    original_receive = request.receive

    async def limited_receive():
        nonlocal received
        message = await original_receive()
        if message.get("type") == "http.request":
            received += len(message.get("body") or b"")
            if received > limit:
                raise _RequestBodyTooLarge()
        return message

    request._receive = limited_receive
    try:
        return await call_next(request)
    except _RequestBodyTooLarge:
        return JSONResponse(
            status_code=413,
            content={
                "detail": "请求体超过大小上限",
                "trace_id": get_trace_id(),
            },
            headers={"X-Trace-Id": get_trace_id()},
        )


@app.middleware("http")
async def trace_id_middleware(request: Request, call_next):
    raw = request.headers.get("x-trace-id") or request.headers.get("x-request-id")
    tid = normalize_trace_id(raw) or new_trace_id()
    token = set_trace_id(tid)
    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Trace-Id"] = tid
        _apply_security_headers(response)
        return response
    except Exception:
        logger.exception(
            "request failed trace=%s %s %s", tid, request.method, request.url.path
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "服务器内部错误", "trace_id": tid},
            headers={"X-Trace-Id": tid, **_SECURITY_HEADERS},
        )
    finally:
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %s %.1fms trace=%s",
            request.method,
            request.url.path,
            status_code,
            elapsed_ms,
            tid,
        )
        reset_trace_id(token)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    _: Request, exc: StarletteHTTPException
) -> JSONResponse:
    tid = get_trace_id()
    headers = dict(exc.headers or {})
    headers["X-Trace-Id"] = tid
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "trace_id": tid},
        headers=headers,
    )


def _resolve_path(raw: str) -> Path:
    roots = [*manuscript_roots(), UPLOAD_DIR, SAMPLE_CONTENT_DIR, BASE_DIR / "sample-content"]
    try:
        return resolve_path_within(raw, roots, base_dir=BASE_DIR)
    except PathSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _require_ip(ip_id: str, *, status_code: int = 400) -> str:
    try:
        safe_id = validate_ip_id(ip_id)
    except PathSecurityError as exc:
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    if safe_id not in list_ips():
        raise HTTPException(status_code=status_code, detail=f"未知 IP: {safe_id}")
    return safe_id


def _episode_summary(row: dict) -> EpisodeSummary:
    return EpisodeSummary(
        ip_id=row["ip_id"],
        episode_id=row["episode_id"],
        title=row["title"],
        export_dir=row["export_dir"],
        audio_path=row.get("audio_path") or "",
        rights_kind=row["rights_kind"],
        status=row.get("status") or "produced",
        platform_url=row.get("platform_url") or "",
        created_at=row["created_at"],
        updated_at=row.get("updated_at") or row["created_at"],
    )


def _episode_detail(row: dict) -> EpisodeDetail:
    base = _episode_summary(row)
    return EpisodeDetail(
        **base.model_dump(),
        meta_path=row.get("meta_path") or "",
        upload_guide_path=row.get("upload_guide_path") or "",
        voice_id=row.get("voice_id") or "",
        disclosure=row.get("disclosure") or "",
    )


def _ambient_arg(value: str | None) -> str | None:
    """校验环境音参数；空值交给下游默认，非法值返回 400。"""
    if value is None or not str(value).strip():
        return None
    try:
        return normalize_ambient(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _job_response(row: dict) -> JobStatusResponse:
    return JobStatusResponse(
        job_id=row["id"],
        ip_id=row["ip_id"],
        manuscript_path=row["manuscript_path"],
        tts_provider=row.get("tts_provider") or "",
        ambient=row.get("ambient") or "",
        voice_id=row.get("voice_id") or "",
        reading_style=row.get("reading_style") or "",
        book_id=row.get("book_id") or "",
        default_rights_kind=row.get("default_rights_kind") or "",
        default_rights_source=row.get("default_rights_source") or "",
        status=row["status"],
        error=row.get("error") or "",
        episode_id=row.get("episode_id") or "",
        title=row.get("title") or "",
        audio_path=row.get("audio_path") or "",
        export_dir=row.get("export_dir") or "",
        upload_guide_path=row.get("upload_guide_path") or "",
        created_at=row.get("created_at") or "",
        updated_at=row.get("updated_at") or "",
        started_at=row.get("started_at") or "",
        finished_at=row.get("finished_at") or "",
        trace_id=row.get("trace_id") or "",
        retry_count=int(row.get("retry_count") or 0),
        max_retries=int(
            row["max_retries"] if row.get("max_retries") is not None else 3
        ),
        next_retry_at=row.get("next_retry_at") or "",
    )


def _safe_upload_name(name: str) -> str:
    base = Path(name).name
    if not base or base in {".", ".."} or not _SAFE_NAME.match(base):
        raise HTTPException(status_code=400, detail=f"非法文件名: {name}")
    if Path(base).suffix.lower() not in {".md", ".txt", ".markdown"}:
        raise HTTPException(status_code=400, detail="仅支持 .md / .txt")
    return base


_COMPOSE_MAX_CHARS = 50_000


def _compose_title(text: str, title: str | None) -> str:
    if title and title.strip():
        return title.strip()[:80]
    for line in text.splitlines():
        s = line.strip().lstrip("#").strip()
        if s:
            return s[:40]
    return "口述"


def _compose_filename(title: str) -> str:
    cleaned = re.sub(r"[^\w\-\u4e00-\u9fff]+", "-", title, flags=re.UNICODE).strip("-")
    if not cleaned:
        cleaned = "口述"
    stamp = datetime.now(timezone.utc).strftime("%m%d-%H%M%S")
    suffix = uuid.uuid4().hex[:6]
    name = f"{cleaned[:40]}-{stamp}-{suffix}.md"
    return _safe_upload_name(name)


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _write_compose_manuscript(
    *,
    dest: Path,
    title: str,
    body: str,
    rights_kind: str,
    rights_source: str,
) -> None:
    kind = (rights_kind or "original").strip().lower() or "original"
    source = (rights_source or "工厂页口述").strip() or "工厂页口述"
    episode_id = dest.stem
    content = (
        "---\n"
        f"episode_id: {_yaml_quote(episode_id)}\n"
        f"title: {_yaml_quote(title)}\n"
        "rights:\n"
        f"  kind: {kind}\n"
        f"  source: {_yaml_quote(source)}\n"
        "---\n\n"
        f"{body.rstrip()}\n"
    )
    atomic_write_text(dest, content)


@app.get("/api/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    if auth_required() and not is_authenticated_request(request):
        return HealthResponse(status="ok", version=__version__)
    counts = job_store.count_by_status()
    return HealthResponse(
        status="ok",
        version=__version__,
        tts_provider=TTS_PROVIDER,
        jobs=JobCounts(**counts),
        workers=worker_count(),
        worker_target=JOB_WORKER_COUNT,
        ffmpeg_available=bool(shutil.which("ffmpeg")),
        breath_enabled=bool(TTS_BREATH_ENABLED and shutil.which("ffmpeg")),
        ambient_enabled=bool(TTS_AMBIENT_ENABLED and shutil.which("ffmpeg")),
        ambient_choices=[
            {"id": item[0], "label": item[1]} for item in TTS_AMBIENT_CHOICES
        ],
        voices=list(
            QWEN_TTS_VOICE_CHOICES
            if (TTS_PROVIDER or "edge").strip().lower() == "qwen"
            else TTS_VOICE_CHOICES
        ),
        voice_choices=[
            {
                "id": voice_id,
                "label": TTS_VOICE_LABELS.get(voice_id, voice_id),
            }
            for voice_id in (
                QWEN_TTS_VOICE_CHOICES
                if (TTS_PROVIDER or "edge").strip().lower() == "qwen"
                else TTS_VOICE_CHOICES
            )
        ],
        reading_presets=list_presets(),
        tts_providers=list_provider_names(),
        tts=provider_status(),
    )


@app.get("/api/auth/status", response_model=AuthStatusResponse)
def auth_status(request: Request) -> AuthStatusResponse:
    return AuthStatusResponse(
        auth_required=auth_required(),
        authenticated=is_authenticated_request(request),
        login_configured=token_configured(),
    )


@app.post("/api/auth/login", response_model=AuthStatusResponse)
def auth_login(
    req: AuthLoginRequest, request: Request, response: Response
) -> AuthStatusResponse:
    if not auth_required():
        raise HTTPException(status_code=400, detail="未启用访问鉴权")
    if not token_configured():
        raise HTTPException(status_code=503, detail="服务未配置访问令牌")
    if not login_allowed(request):
        raise HTTPException(
            status_code=429,
            detail="登录尝试过于频繁，请稍后再试",
            headers={"Retry-After": "300"},
        )
    role = login_role(req.token)
    if not role:
        record_login_failure(request)
        raise HTTPException(status_code=401, detail="访问令牌无效")
    clear_login_failures(request)
    response.set_cookie(
        key=API_AUTH_COOKIE_NAME,
        value=make_session_value(role=role),
        max_age=API_AUTH_COOKIE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=bool(API_AUTH_COOKIE_SECURE or request.url.scheme == "https"),
        path="/",
    )
    return AuthStatusResponse(
        auth_required=True, authenticated=True, login_configured=True
    )


@app.post("/api/auth/logout", response_model=AuthStatusResponse)
def auth_logout(request: Request, response: Response) -> AuthStatusResponse:
    response.delete_cookie(
        key=API_AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=bool(API_AUTH_COOKIE_SECURE or request.url.scheme == "https"),
    )
    return AuthStatusResponse(
        auth_required=auth_required(),
        authenticated=not auth_required(),
        login_configured=token_configured(),
    )


def _ip_items() -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for ip_id in list_ips():
        display_name = ip_id
        voice_id = ""
        try:
            profile = load_ip(ip_id)
            display_name = profile.display_name or ip_id
            voice_id = profile.voice_id or ""
        except (OSError, ValueError):
            pass
        items.append(
            {"id": ip_id, "display_name": display_name, "voice_id": voice_id}
        )
    return items


@app.get("/api/ips")
def ips() -> dict:
    return {
        "ips": list_ips(),
        "items": _ip_items(),
        "voice_labels": {
            voice_id: TTS_VOICE_LABELS.get(voice_id, voice_id)
            for voice_id in TTS_VOICE_CHOICES
        },
    }


@app.get("/api/statuses", response_model=StatusCatalogResponse)
def statuses() -> StatusCatalogResponse:
    return StatusCatalogResponse(
        statuses=list(EPISODE_STATUSES),
        transitions={k: sorted(v) for k, v in ALLOWED_TRANSITIONS.items()},
    )


@app.get("/api/episodes", response_model=EpisodeListResponse)
def episodes(
    ip_id: str | None = Query(default=None),
    status: EpisodeStatus | None = Query(default=None),
) -> EpisodeListResponse:
    rows = list_episodes(ip_id=ip_id, status=status)
    return EpisodeListResponse(episodes=[_episode_summary(r) for r in rows])


@app.get("/api/episodes/{ip_id}/{episode_id}", response_model=EpisodeDetail)
def episode_detail(ip_id: str, episode_id: str) -> EpisodeDetail:
    row = get_episode(ip_id, episode_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到节目 {ip_id}/{episode_id}")
    return _episode_detail(row)


@app.get("/api/episodes/{ip_id}/{episode_id}/audio")
def episode_audio(
    ip_id: str,
    episode_id: str,
    download: bool = Query(default=False),
) -> FileResponse:
    row = get_episode(ip_id, episode_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到节目 {ip_id}/{episode_id}")
    audio = Path(row["audio_path"])
    if not audio.is_file():
        raise HTTPException(status_code=404, detail=f"音频不存在: {audio}")
    suffix = audio.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
    }.get(suffix, "application/octet-stream")
    return FileResponse(
        audio,
        media_type=media,
        filename=audio.name,
        content_disposition_type="attachment" if download else "inline",
    )


def _temp_output(prefix: str, suffix: str) -> Path:
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=suffix)
    os.close(fd)
    Path(name).unlink(missing_ok=True)
    return Path(name)


def _remove_temp(path: Path):
    def _cleanup() -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    return BackgroundTask(_cleanup)


def _normalize_bundle_filters(
    ip_id: str | None, book_id: str | None, status: str | None
) -> tuple[str | None, str | None, str | None]:
    try:
        normalized_status = normalize_filter_status(status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return (
        (ip_id or "").strip() or None,
        (book_id or "").strip() or None,
        normalized_status,
    )


def _bundle_targets(
    ip_id: str | None, book_id: str | None
) -> list[tuple[str, str | None]]:
    ips = list_ips()
    if ip_id:
        if ip_id not in ips:
            raise HTTPException(status_code=404, detail=f"未知 IP: {ip_id}")
        return [(ip_id, book_id)]
    if book_id:
        try:
            summaries = list_books()
        except BookImportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        targets = [
            (str(item.get("ip_id") or ""), book_id)
            for item in summaries
            if str(item.get("book_id") or "") == book_id
            and str(item.get("ip_id") or "") in ips
        ]
        if not targets:
            raise HTTPException(status_code=404, detail=f"未找到书籍: {book_id}")
        return targets
    return [(ip, None) for ip in ips]


def _bundle_items(
    ip_id: str | None, book_id: str | None, status: str | None
) -> list[dict]:
    items: list[dict] = []
    for target_ip, target_book in _bundle_targets(ip_id, book_id):
        try:
            items.extend(
                collect_audio_items(
                    ip_id=target_ip, book_id=target_book, status=status
                )
            )
        except FileNotFoundError as exc:
            if ip_id or not book_id:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            continue
        except BookImportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not items:
        labels: list[str] = []
        if book_id:
            labels.append("指定书籍")
        if status:
            labels.append(f"状态={status}")
        suffix = f"（筛选：{'、'.join(labels)}）" if labels else ""
        raise HTTPException(
            status_code=404, detail=f"当前筛选范围尚未产出任何音频{suffix}"
        )
    return items


def _bundle_safe_title(
    ip_id: str | None, book_id: str | None, items: list[dict] | None = None
) -> str:
    """打包/合并文件名默认取书籍标题，其次单篇文稿标题。"""
    title = ""
    if book_id:
        candidate_ips: list[str] = []
        if ip_id:
            candidate_ips.append(ip_id)
        if items:
            for it in items:
                item_ip = str(it.get("ip_id") or "")
                if item_ip and item_ip not in candidate_ips:
                    candidate_ips.append(item_ip)
        for candidate_ip in candidate_ips:
            try:
                title = str(
                    load_book(candidate_ip, book_id).get("title") or book_id
                )
                break
            except (FileNotFoundError, BookImportError):
                continue
        if not title:
            title = book_id
    elif items:
        titles = {str(it.get("title") or "").strip() for it in items}
        titles.discard("")
        if len(titles) == 1:
            title = next(iter(titles))
        else:
            book_refs = {
                (
                    str(it.get("ip_id") or ""),
                    str(it.get("book_id") or ""),
                )
                for it in items
                if it.get("book_id")
            }
            if len(book_refs) == 1:
                ref_ip, ref_book = next(iter(book_refs))
                try:
                    title = str(
                        load_book(ref_ip, ref_book).get("title") or ref_book
                    )
                except (FileNotFoundError, BookImportError):
                    title = ref_book
            if not title:
                episode_to_book: dict[tuple[str, str], str] = {}
                try:
                    summaries = (
                        list_books(ip_id=ip_id) if ip_id else list_books()
                    )
                except BookImportError:
                    summaries = []
                for summary in summaries:
                    summary_ip = str(summary.get("ip_id") or "")
                    bid = str(summary.get("book_id") or "")
                    if not bid:
                        continue
                    try:
                        meta = load_book(summary_ip, bid)
                    except (FileNotFoundError, BookImportError):
                        continue
                    book_title = str(
                        meta.get("title") or summary.get("title") or bid
                    )
                    for ch in meta.get("chapters") or []:
                        ep = str(ch.get("episode_id") or "")
                        if ep:
                            episode_to_book.setdefault(
                                (summary_ip, ep), book_title
                            )
                matched = {
                    episode_to_book.get(
                        (
                            str(it.get("ip_id") or ""),
                            str(it.get("episode_id") or ""),
                        )
                    )
                    for it in items
                }
                if matched and None not in matched:
                    unique = {m for m in matched if m}
                    if len(unique) == 1:
                        title = next(iter(unique))
            if not title:
                title = str(items[0].get("title") or "")
    if not title:
        title = ip_id or "全部音频"
    cleaned = re.sub(r"[^\w\-\u4e00-\u9fff]+", "-", title).strip("-")
    return cleaned or (ip_id or "音频")


@app.get("/api/audio/export.zip")
def audio_export_zip(
    ip_id: str | None = Query(default=None),
    book_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> FileResponse:
    """把筛选范围内已产出的全部音频打包成 zip。"""
    ip_scope, book_scope, status_filter = _normalize_bundle_filters(
        ip_id, book_id, status
    )
    items = _bundle_items(ip_scope, book_scope, status_filter)
    title = _bundle_safe_title(ip_scope, book_scope, items)
    tmp = _temp_output("vip-audio-", ".zip")
    try:
        write_audio_zip(
            items,
            tmp,
            manifest={
                "ip_id": ip_scope or "",
                "book_id": book_scope or "",
                "status": status_filter or "",
                "title": title,
            },
        )
    except AudioBundleError as exc:
        tmp.unlink(missing_ok=True)
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return FileResponse(
        tmp,
        media_type="application/zip",
        filename=f"{title}.zip",
        background=_remove_temp(tmp),
    )


@app.get("/api/audio/merged.mp3")
def audio_merged_mp3(
    ip_id: str | None = Query(default=None),
    book_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> FileResponse:
    """把筛选范围内已产出的音频按顺序合并成单个 MP3。"""
    ip_scope, book_scope, status_filter = _normalize_bundle_filters(
        ip_id, book_id, status
    )
    items = _bundle_items(ip_scope, book_scope, status_filter)
    title = _bundle_safe_title(ip_scope, book_scope, items)
    tmp = _temp_output("vip-merged-", ".mp3")
    try:
        merge_audio_files(items, tmp)
    except AudioBundleError as exc:
        tmp.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return FileResponse(
        tmp,
        media_type="audio/mpeg",
        filename=f"{title}.mp3",
        background=_remove_temp(tmp),
    )


@app.get("/api/episodes/{ip_id}/{episode_id}/export.zip")
def episode_export_zip(ip_id: str, episode_id: str) -> StreamingResponse:
    row = get_episode(ip_id, episode_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到节目 {ip_id}/{episode_id}")
    export_dir = Path(row["export_dir"])
    if not export_dir.is_dir():
        raise HTTPException(status_code=404, detail="导出目录不存在")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(export_dir.iterdir()):
            if path.is_file():
                zf.write(path, arcname=path.name)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{ip_id}-{episode_id}.zip"'
        },
    )


@app.get("/api/episodes/{ip_id}/{episode_id}/upload-guide")
def episode_upload_guide(ip_id: str, episode_id: str) -> FileResponse:
    row = get_episode(ip_id, episode_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到节目 {ip_id}/{episode_id}")
    guide = Path(row.get("upload_guide_path") or "")
    if not guide.is_file():
        export_dir = Path(row["export_dir"])
        for name in ("upload-guide.md", "netease-upload.md"):
            fallback = export_dir / name
            if fallback.is_file():
                guide = fallback
                break
    if not guide.is_file():
        raise HTTPException(status_code=404, detail="上传清单不存在")
    return FileResponse(guide, media_type="text/markdown; charset=utf-8", filename=guide.name)


@app.patch(
    "/api/episodes/{ip_id}/{episode_id}/status",
    response_model=StatusUpdateResponse,
)
def episode_status(
    ip_id: str, episode_id: str, req: StatusUpdateRequest
) -> StatusUpdateResponse:
    try:
        row = update_status(
            ip_id,
            episode_id,
            req.status,
            platform_url=req.platform_url,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StatusError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return StatusUpdateResponse(
        ok=True,
        episode=_episode_detail(row),
        message=f"状态已更新为 {row['status']}",
    )


@app.post("/api/rights/check", response_model=RightsCheckResponse)
def rights_check(req: RightsCheckRequest) -> RightsCheckResponse:
    path = _resolve_path(req.manuscript_path)
    try:
        manuscript = load_manuscript(path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    verdict = check_rights(manuscript)
    return RightsCheckResponse(
        ok=verdict.ok,
        reason=verdict.reason,
        episode_id=manuscript.episode_id,
        title=manuscript.title,
        rights_kind=manuscript.rights.kind,
        source=manuscript.rights.source,
    )


@app.post("/api/produce", response_model=ProduceResponse)
def produce(req: ProduceRequest) -> ProduceResponse:
    ip_id = _require_ip(req.ip_id)
    path = _resolve_path(req.manuscript_path)
    ambient_value = _ambient_arg(req.ambient)
    try:
        package = produce_episode(
            ip_id=ip_id,
            manuscript_path=path,
            tts_provider=req.tts_provider,
            ambient=ambient_value,
            voice_id=req.voice_id,
            reading_style=req.reading_style,
            default_rights_kind=req.default_rights_kind,
            default_rights_source=req.default_rights_source,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ProduceResponse(
        ok=True,
        ip_id=package.ip_id,
        episode_id=package.episode_id,
        title=package.title,
        export_dir=str(package.export_dir),
        audio_path=str(package.audio_path),
        upload_guide_path=str(package.upload_guide_path),
        disclosure=package.disclosure,
        rights_kind=package.rights_kind,
        status="produced",
        message="导出包已生成，按 netease-upload.md 手工上传网易云播客",
    )


@app.post("/api/uploads", response_model=UploadResponse)
async def upload_manuscripts(
    ip_id: str = Form(...),
    files: list[UploadFile] = File(...),
    default_rights_kind: str | None = Form(default=None),
    default_rights_source: str | None = Form(default=None),
    enqueue: bool = Form(default=True),
    tts_provider: str | None = Form(default=None),
    ambient: str | None = Form(default=None),
    voice_id: str | None = Form(default=None),
    reading_style: str | None = Form(default=None),
    force: bool = Form(default=False),
) -> UploadResponse:
    """上传已切好的文稿；可选立刻入队产出。"""
    ip_id = _require_ip(ip_id)
    ambient_value = _ambient_arg(ambient)
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=400, detail=f"一次最多上传 {MAX_UPLOAD_FILES} 个文件"
        )
    dest_dir = UPLOAD_DIR / ip_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    declared_sizes = [f.size for f in files if f.size is not None]
    if any(size > MAX_BOOK_BYTES for size in declared_sizes):
        raise HTTPException(
            status_code=400,
            detail=f"单文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
        )
    if sum(declared_sizes) > MAX_UPLOAD_TOTAL_BYTES:
        raise HTTPException(
            status_code=400,
            detail=(
                "单次上传总大小不能超过 "
                f"{MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} MB"
            ),
        )
    saved: list[dict] = []
    paths: list[Path] = []
    book_metas: list[dict] = []
    total_bytes = 0
    for f in files:
        raw_name = Path(f.filename or "untitled.md").name
        if raw_name.lower().endswith(".epub"):
            data = await f.read(MAX_BOOK_BYTES + 1)
            if not data:
                raise HTTPException(status_code=400, detail=f"空文件: {raw_name}")
            if len(data) > MAX_BOOK_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"整本文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
                )
            total_bytes += len(data)
            if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "单次上传总大小不能超过 "
                        f"{MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} MB"
                    ),
                )
            try:
                meta = save_book(
                    data,
                    raw_name,
                    ip_id=ip_id,
                    rights_kind=default_rights_kind or "",
                    rights_source=default_rights_source or "工厂页上传默认",
                )
            except BookImportError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            book_metas.append(meta)
            saved.append(
                {
                    "filename": raw_name,
                    "format": "epub",
                    "book_id": meta["book_id"],
                    "chapter_count": meta["chapter_count"],
                    "book_dir": meta["book_dir"],
                    "quality_issues": meta.get("quality_issues") or [],
                    "quality_issue_count": int(meta.get("quality_issue_count") or 0),
                    "quality_blocked": bool(meta.get("quality_blocked")),
                    "chapters": [
                        {
                            "episode_id": ch["episode_id"],
                            "title": ch["title"],
                            "manuscript_path": ch["manuscript_path"],
                        }
                        for ch in meta["chapters"]
                    ],
                }
            )
            continue
        name = _safe_upload_name(raw_name)
        target = dest_dir / name
        data = await f.read(MAX_BOOK_BYTES + 1)
        if not data:
            raise HTTPException(status_code=400, detail=f"空文件: {name}")
        if len(data) > MAX_BOOK_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"单文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
            )
        total_bytes += len(data)
        if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
            raise HTTPException(
                status_code=400,
                detail=(
                    "单次上传总大小不能超过 "
                    f"{MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} MB"
                ),
            )
        atomic_write_bytes(target, data)
        paths.append(target)
        saved.append({"filename": name, "path": str(target)})

    message = f"已保存 {len(saved)} 个文件"
    if enqueue and paths:
        batch = enqueue_batch(
            ip_id=ip_id,
            manuscript_paths=paths,
            tts_provider=tts_provider,
            ambient=ambient_value,
            voice_id=voice_id,
            reading_style=reading_style,
            force=force,
            default_rights_kind=default_rights_kind,
            default_rights_source=default_rights_source,
        )
        message += (
            f"；入队 {batch['queued_count']}，跳过 {batch['skipped_count']}"
        )
        for item in batch["queued"]:
            for s in saved:
                if s.get("path") == item["manuscript_path"]:
                    s["job_id"] = item["job_id"]
                    s["episode_id"] = item.get("episode_id")
        for item in batch["skipped"]:
            for s in saved:
                if s.get("path") == item["manuscript_path"]:
                    s["skipped"] = item.get("reason")
                    s["episode_id"] = item.get("episode_id")
                    s["audio_path"] = item.get("audio_path")
    if enqueue and book_metas:
        saved_books = [s for s in saved if s.get("format") == "epub"]
        for meta, saved_book in zip(book_metas, saved_books, strict=True):
            issue_count = int(meta.get("quality_issue_count") or 0)
            if meta.get("quality_blocked"):
                saved_book["queued_count"] = 0
                saved_book["skipped_count"] = meta["chapter_count"]
                saved_book["enqueue_skipped"] = "quality_blocked"
                message += (
                    f"；《{meta['title']}》自动拆 {meta['chapter_count']} 章，"
                    f"发现 {issue_count} 条导入质量提示，已暂缓自动入队，"
                    "请在书籍管理中检查章节后再生成"
                )
                continue
            book_batch = enqueue_book(
                ip_id=ip_id,
                book_id=meta["book_id"],
                tts_provider=tts_provider,
                ambient=ambient_value,
                voice_id=voice_id,
                reading_style=reading_style,
                force=force,
            )
            saved_book["queued_count"] = book_batch["queued_count"]
            saved_book["skipped_count"] = book_batch["skipped_count"]
            message += (
                f"；《{meta['title']}》自动拆 {meta['chapter_count']} 章，"
                f"入队 {book_batch['queued_count']}，跳过 {book_batch['skipped_count']}"
            )
            if issue_count:
                message += f"（有 {issue_count} 条导入质量提示，请在书籍管理中确认）"

    return UploadResponse(ok=True, ip_id=ip_id, saved=saved, message=message)


@app.post("/api/preview")
def preview_speech(req: PreviewRequest):
    """合成前短片试听：截断正文，默认 edge，返回音频（不入队）。"""
    ip_id = _require_ip(req.ip_id)
    body = (req.text or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="请输入要试听的文本")
    clip = clip_for_preview(body)
    if not clip:
        raise HTTPException(status_code=400, detail="没有可试听的文字")
    ambient_value = _ambient_arg(req.ambient)
    provider = (req.tts_provider or TTS_PROVIDER or "edge").strip().lower()
    try:
        consume_budget(provider, len(clip))
    except BudgetExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    try:
        path = preview_temp_mp3(
            ip_id=ip_id,
            text=body,
            voice_id=req.voice_id,
            reading_style=req.reading_style,
            ambient=ambient_value,
            tts_provider=req.tts_provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("试听合成失败")
        raise HTTPException(
            status_code=502,
            detail="试听服务暂时不可用，请稍后重试或切换 TTS 引擎",
        ) from exc

    def _cleanup() -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    suffix = path.suffix.lower() or ".mp3"
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
        ".m4a": "audio/mp4",
        ".flac": "audio/flac",
    }.get(suffix, "audio/mpeg")
    return FileResponse(
        path,
        media_type=media,
        filename=f"preview{suffix}",
        background=BackgroundTask(_cleanup),
        headers={"Cache-Control": "no-store"},
    )


_QWEN_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_PREVIEW_MEDIA = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "pcm": "application/octet-stream",
}


def _safe_voice_id(voice_id: str) -> str:
    value = (voice_id or "").strip()
    if not _QWEN_VOICE_ID_RE.match(value) or ".." in value:
        raise HTTPException(status_code=400, detail="非法 voice_id")
    return value


def _save_voice_preview(voice_id: str, data: bytes, fmt: str) -> str:
    ext = (fmt or "wav").strip().lower()
    if ext not in _PREVIEW_MEDIA:
        ext = "wav"
    if not data or not _QWEN_VOICE_ID_RE.match(voice_id) or ".." in voice_id:
        return ""
    if len(data) > MAX_VOICE_PREVIEW_BYTES:
        logger.warning("音色试听文件超过上限，已丢弃: %s", voice_id)
        return ""
    target = VOICE_PREVIEW_DIR / f"{voice_id}.{ext}"
    atomic_write_bytes(target, data)
    return f"/api/qwen/voices/{voice_id}/preview"


async def _poll_voice_status(voice_id: str) -> tuple[str, bool, str]:
    try:
        polled = await poll_voice_ready(
            voice_id,
            timeout_sec=QWEN_VOICE_POLL_TIMEOUT_SEC,
            interval_sec=QWEN_VOICE_POLL_INTERVAL_SEC,
        )
    except QwenVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    status = str(polled.get("status") or "")
    ready = status.upper() == "OK"
    request_id = polled.get("request_id") or ""
    return status, ready, request_id


@app.post("/api/qwen/voices/design", response_model=QwenVoiceCreateResponse)
async def qwen_voice_design(
    req: QwenVoiceDesignRequest,
) -> QwenVoiceCreateResponse:
    """Qwen 音色设计：文字描述生成新音色（带试听音频）。"""
    try:
        created = await create_design_voice(
            voice_prompt=req.voice_prompt,
            preview_text=req.preview_text,
            target_model=req.target_model,
            prefix=req.prefix,
            language_hints=req.language_hints,
            sample_rate=req.sample_rate,
            response_format=req.response_format,
        )
    except QwenVoiceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except QwenVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    voice_id = created["voice_id"]
    preview_url = _save_voice_preview(
        voice_id,
        created.get("preview_audio") or b"",
        created.get("preview_format") or req.response_format,
    )
    status = ""
    ready = False
    request_id = created.get("request_id") or ""
    if req.wait:
        status, ready, polled_request_id = await _poll_voice_status(voice_id)
        request_id = polled_request_id or request_id
    message = (
        "音色已就绪，可用于合成"
        if ready
        else ("音色审核中，稍后用 GET /api/qwen/voices/{id} 查询" if req.wait else "音色已创建")
    )
    return QwenVoiceCreateResponse(
        ok=True,
        voice_id=voice_id,
        target_model=created.get("target_model") or "",
        status=status,
        ready=ready,
        preview_audio_url=preview_url,
        request_id=request_id,
        message=message,
    )


@app.post("/api/qwen/voices/clone", response_model=QwenVoiceCreateResponse)
async def qwen_voice_clone(
    consent: bool = Form(default=False),
    audio: UploadFile | None = File(default=None),
    audio_url: str | None = Form(default=None),
    target_model: str | None = Form(default=None),
    prefix: str | None = Form(default=None),
    language_hint: str | None = Form(default=None),
    max_prompt_audio_length: float | None = Form(default=None),
    enable_preprocess: bool | None = Form(default=None),
    enable_volume_normalization: bool | None = Form(default=None),
    wait: bool = Form(default=True),
) -> QwenVoiceCreateResponse:
    """Qwen 声音复刻：上传本人/已授权参考音频（或公网 URL）创建音色。"""
    if not consent:
        raise HTTPException(
            status_code=400,
            detail=(
                "声音复刻需确认 consent=true：仅可复刻本人或已获明确授权的声音，"
                "禁止复刻他人或明星声纹"
            ),
        )
    audio_source = ""
    if audio is not None and audio.filename:
        data = await audio.read(MAX_CLONE_AUDIO_BYTES + 1)
        try:
            audio_source = audio_bytes_to_data_uri(data, audio.filename)
        except QwenVoiceValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif audio_url and audio_url.strip():
        audio_source = audio_url.strip()
    else:
        raise HTTPException(
            status_code=400,
            detail="请上传参考音频文件（audio）或提供公网音频链接（audio_url）",
        )

    hints = [language_hint] if language_hint and language_hint.strip() else None
    try:
        created = await create_clone_voice(
            audio_source=audio_source,
            target_model=target_model,
            prefix=prefix,
            language_hints=hints,
            max_prompt_audio_length=max_prompt_audio_length,
            enable_preprocess=enable_preprocess,
            enable_volume_normalization=enable_volume_normalization,
        )
    except QwenVoiceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except QwenVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    voice_id = created["voice_id"]
    status = ""
    ready = False
    request_id = created.get("request_id") or ""
    if wait:
        status, ready, polled_request_id = await _poll_voice_status(voice_id)
        request_id = polled_request_id or request_id
    message = (
        "音色已就绪，可用于合成"
        if ready
        else ("音色审核中，稍后用 GET /api/qwen/voices/{id} 查询" if wait else "音色已创建")
    )
    return QwenVoiceCreateResponse(
        ok=True,
        voice_id=voice_id,
        target_model=created.get("target_model") or "",
        status=status,
        ready=ready,
        preview_audio_url="",
        request_id=request_id,
        message=message,
    )


@app.get("/api/qwen/voices")
async def qwen_voice_list(
    prefix: str | None = Query(default=None),
    page_index: int = Query(default=0, ge=0),
    page_size: int = Query(default=10, ge=1, le=100),
) -> dict:
    try:
        return await list_voices(
            prefix=prefix, page_index=page_index, page_size=page_size
        )
    except QwenVoiceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except QwenVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/qwen/voices/{voice_id}")
async def qwen_voice_detail(voice_id: str) -> dict:
    value = _safe_voice_id(voice_id)
    try:
        return await query_voice(value)
    except QwenVoiceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except QwenVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.delete("/api/qwen/voices/{voice_id}")
async def qwen_voice_delete(voice_id: str) -> dict:
    value = _safe_voice_id(voice_id)
    try:
        result = await delete_voice(value)
    except QwenVoiceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except QwenVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    for ext in ("wav", "mp3", "pcm"):
        (VOICE_PREVIEW_DIR / f"{value}.{ext}").unlink(missing_ok=True)
    return result


@app.get("/api/qwen/voices/{voice_id}/preview")
def qwen_voice_preview(voice_id: str) -> FileResponse:
    value = _safe_voice_id(voice_id)
    for ext in ("wav", "mp3", "pcm"):
        candidate = VOICE_PREVIEW_DIR / f"{value}.{ext}"
        if candidate.is_file():
            return FileResponse(
                candidate,
                media_type=_PREVIEW_MEDIA[ext],
                filename=candidate.name,
                headers={"Cache-Control": "no-store"},
            )
    raise HTTPException(status_code=404, detail="音色试听不存在")


@app.post("/api/books/split-preview")
async def books_split_preview(file: UploadFile = File(...)) -> dict:
    """仅预览整本拆章结果，不落盘、不入队。"""
    data = await file.read(MAX_BOOK_BYTES + 1)
    if len(data) > MAX_BOOK_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"整本文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
        )
    try:
        parsed = split_book_bytes(file.filename or "book", data)
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    chapters = [
        {
            "index": idx,
            "title": ch.title,
            "chars": len(ch.body),
            "preview": ch.body[:80],
        }
        for idx, ch in enumerate(parsed.chapters, start=1)
    ]
    return {
        "ok": True,
        "title": parsed.title,
        "source_format": parsed.source_format,
        "chapter_count": len(chapters),
        "chapters": chapters,
        "quality_issues": parsed.quality_issues,
        "quality_issue_count": len(parsed.quality_issues),
        "quality_blocked": quality_issues_block(parsed.quality_issues),
    }


@app.post("/api/books/import")
async def books_import(
    ip_id: str = Form(...),
    file: UploadFile = File(...),
    rights_kind: str = Form(default="original"),
    rights_source: str = Form(default="整本导入"),
    enqueue: bool = Form(default=True),
    tts_provider: str | None = Form(default=None),
    ambient: str | None = Form(default=None),
    voice_id: str | None = Form(default=None),
    reading_style: str | None = Form(default=None),
    force: bool = Form(default=False),
) -> dict:
    """整本导入：自动拆章 → 落盘章节文稿 → 可选批量入队。"""
    ip_id = _require_ip(ip_id)
    ambient_value = _ambient_arg(ambient)
    data = await file.read(MAX_BOOK_BYTES + 1)
    if len(data) > MAX_BOOK_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"整本文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
        )
    try:
        meta = save_book(
            data,
            file.filename or "book",
            ip_id=ip_id,
            rights_kind=rights_kind,
            rights_source=rights_source,
        )
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    queued: list[dict] = []
    skipped: list[dict] = []
    enqueue_skipped = ""
    if enqueue and meta.get("quality_blocked"):
        enqueue_skipped = "quality_blocked"
    elif enqueue:
        try:
            batch = enqueue_book(
                ip_id=ip_id,
                book_id=meta["book_id"],
                tts_provider=tts_provider,
                ambient=ambient_value,
                voice_id=voice_id,
                reading_style=reading_style,
                force=force,
            )
        except (FileNotFoundError, BookImportError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        queued = batch["queued"]
        skipped = batch["skipped"]
    try:
        detail = book_detail(ip_id, meta["book_id"])
    except (FileNotFoundError, BookImportError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "ok": True,
        **detail,
        "queued": queued,
        "skipped": skipped,
        "queued_count": len(queued),
        "skipped_count": len(skipped),
        "enqueue_skipped": enqueue_skipped,
    }


@app.get("/api/books")
def books_list(ip_id: str | None = Query(default=None)) -> dict:
    try:
        return {"books": list_books(ip_id=ip_id)}
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _book_is_completed(book: dict) -> bool:
    jobs = book.get("jobs") or {}
    total = int(book.get("chapter_count") or jobs.get("total") or 0)
    if total <= 0:
        return False
    if int(jobs.get("succeeded") or 0) < total:
        return False
    return not any(
        int(jobs.get(key) or 0) > 0
        for key in ("queued", "running", "failed", "pending")
    )


@app.get("/api/books/export.zip")
def books_export_completed_zip(ip_id: str | None = Query(default=None)) -> FileResponse:
    """把当前范围内所有已完成书籍按书分目录打包成一个 zip。"""
    try:
        books = list_books(ip_id=ip_id)
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    completed = [b for b in books if _book_is_completed(b)]
    if not completed:
        raise HTTPException(status_code=404, detail="没有已完成的书籍可打包")

    tmp = _temp_output("vip-books-", ".zip")
    used_folders: set[str] = set()
    total_audio = 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for book in completed:
                try:
                    detail = book_detail(book["ip_id"], book["book_id"])
                except (FileNotFoundError, BookImportError):
                    continue
                audio_entries: list[tuple[str, Path]] = []
                used_names: set[str] = set()
                for ch in detail.get("chapters") or []:
                    raw = ch.get("audio_path") or ""
                    if not raw:
                        continue
                    audio = Path(raw)
                    if not audio.is_file():
                        continue
                    name = audio.name
                    if name in used_names:
                        stem = audio.stem
                        suffix = audio.suffix
                        index = 2
                        while f"{stem}-{index}{suffix}" in used_names:
                            index += 1
                        name = f"{stem}-{index}{suffix}"
                    used_names.add(name)
                    audio_entries.append((name, audio))
                if not audio_entries:
                    continue
                base = re.sub(
                    r"[^\w\-\u4e00-\u9fff]+",
                    "-",
                    str(detail.get("title") or book["book_id"]),
                ).strip("-") or book["book_id"]
                folder = base
                index = 2
                while folder in used_folders:
                    folder = f"{base}-{index}"
                    index += 1
                used_folders.add(folder)
                for name, audio in audio_entries:
                    zf.write(audio, arcname=f"{folder}/{name}")
                    total_audio += 1
                try:
                    cover = cover_info(book["ip_id"], book["book_id"])
                except BookImportError:
                    cover = None
                if cover is not None:
                    zf.write(cover["path"], arcname=f"{folder}/{cover['filename']}")
                zf.writestr(
                    f"{folder}/book.json",
                    json.dumps(detail, ensure_ascii=False, indent=2),
                )
        if total_audio == 0:
            tmp.unlink(missing_ok=True)
            raise HTTPException(status_code=404, detail="没有已完成的书籍可打包")
    except HTTPException:
        raise
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    filename = f"{ip_id}-已完成书籍.zip" if ip_id else "已完成书籍.zip"
    return FileResponse(
        tmp,
        media_type="application/zip",
        filename=filename,
        background=_remove_temp(tmp),
    )


@app.get("/api/books/{ip_id}/{book_id}")
def books_detail(ip_id: str, book_id: str) -> dict:
    try:
        return book_detail(ip_id, book_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/books/{ip_id}/{book_id}/reparse/preview")
async def books_reparse_preview(
    ip_id: str,
    book_id: str,
    file: UploadFile | None = File(default=None),
) -> dict:
    """页面内重新解析预览：默认读取已保存源文件，也可上传新源文件试拆章。"""
    data: bytes | None = None
    filename: str | None = None
    if file is not None:
        data = await file.read(MAX_BOOK_BYTES + 1)
        if len(data) > MAX_BOOK_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"整本文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
            )
        filename = file.filename or "book.txt"
    try:
        return preview_reparse(
            ip_id, book_id, data=data, filename=filename
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/books/{ip_id}/{book_id}/reparse")
async def books_reparse(
    ip_id: str,
    book_id: str,
    file: UploadFile | None = File(default=None),
    title: str | None = Form(default=None),
    enqueue: bool = Form(default=False),
    tts_provider: str | None = Form(default=None),
    ambient: str | None = Form(default=None),
    voice_id: str | None = Form(default=None),
    reading_style: str | None = Form(default=None),
    force: bool = Form(default=False),
) -> dict:
    """页面内重新解析并替换章节结构（原目录先备份；正文未变章节保留音频）。"""
    data: bytes | None = None
    filename: str | None = None
    if file is not None:
        data = await file.read(MAX_BOOK_BYTES + 1)
        if len(data) > MAX_BOOK_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"整本文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB",
            )
        filename = file.filename or "book.txt"
    try:
        result = reparse_book(
            ip_id,
            book_id,
            data=data,
            filename=filename,
            title=title,
            enqueue=enqueue,
            tts_provider=tts_provider,
            ambient=_ambient_arg(ambient),
            voice_id=voice_id,
            reading_style=reading_style,
            force=force,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**result, "book": book_detail(ip_id, book_id)}


@app.get("/api/books/{ip_id}/{book_id}/chapters/{episode_id}")
def books_chapter_content(
    ip_id: str, book_id: str, episode_id: str
) -> dict:
    """获取单章正文（不含 frontmatter），用于书籍管理页微调后重新生成。"""
    try:
        return get_chapter_content(ip_id, book_id, episode_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/books/{ip_id}/{book_id}/chapters/{episode_id}")
def books_update_chapter_content(
    ip_id: str,
    book_id: str,
    episode_id: str,
    req: BookChapterContentRequest,
) -> dict:
    """替换单章正文并保留 frontmatter（权利等）；有活动任务时返回 409。"""
    try:
        result = update_chapter_content(
            ip_id, book_id, episode_id, req.content
        )
        detail = book_detail(ip_id, book_id)
        chapter = next(
            (
                ch
                for ch in detail.get("chapters") or []
                if str(ch.get("episode_id") or "") == str(episode_id)
            ),
            None,
        )
        return {**result, "chapter": chapter, "book": detail}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookChapterBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/books/{ip_id}/{book_id}")
def books_update(ip_id: str, book_id: str, req: BookUpdateRequest) -> dict:
    """修改书籍名称、章节名称或章节顺序（不改变章节 ID 与已有音频关联）。"""
    chapters = (
        [item.model_dump() for item in req.chapters]
        if req.chapters is not None
        else None
    )
    try:
        update_book(ip_id, book_id, title=req.title, chapters=chapters)
        return {"ok": True, "book": book_detail(ip_id, book_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/books/{ip_id}/{book_id}")
def books_delete(ip_id: str, book_id: str) -> dict:
    """删除整本书及其章节任务/导出音频；仍有排队或运行中任务时拒绝。"""
    try:
        return delete_book(ip_id, book_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/books/{ip_id}/{book_id}/retry-failed")
def books_retry_failed(
    ip_id: str, book_id: str, req: BookEnqueueRequest | None = None
) -> dict:
    """复查任务与音频文件，仅重试确实没有音频的失败章节。"""
    body = req or BookEnqueueRequest()
    ambient_value = _ambient_arg(body.ambient)
    try:
        result = recheck_and_retry_book(
            ip_id=ip_id,
            book_id=book_id,
            tts_provider=body.tts_provider,
            ambient=ambient_value,
            voice_id=body.voice_id,
            reading_style=body.reading_style,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**result, "book": book_detail(ip_id, book_id)}


@app.post("/api/books/{ip_id}/{book_id}/enqueue")
def books_enqueue(ip_id: str, book_id: str, req: BookEnqueueRequest) -> dict:
    ambient_value = _ambient_arg(req.ambient)
    try:
        batch = enqueue_book(
            ip_id=ip_id,
            book_id=book_id,
            tts_provider=req.tts_provider,
            ambient=ambient_value,
            voice_id=req.voice_id,
            reading_style=req.reading_style,
            force=req.force,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    detail = book_detail(ip_id, book_id)
    return {**batch, "book": detail}


@app.post("/api/books/{ip_id}/{book_id}/cover")
async def books_upload_cover(
    ip_id: str, book_id: str, file: UploadFile = File(...)
) -> dict:
    """为已导入书籍上传或更换封面（PNG/JPG/WebP，默认最大 8MB）。"""
    data = await file.read(app_config.MAX_BOOK_COVER_BYTES + 1)
    if len(data) > app_config.MAX_BOOK_COVER_BYTES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"封面图片不能超过 "
                f"{app_config.MAX_BOOK_COVER_BYTES // (1024 * 1024)} MB"
            ),
        )
    try:
        result = save_cover(ip_id, book_id, data)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**result, "book": book_detail(ip_id, book_id)}


@app.get("/api/books/{ip_id}/{book_id}/cover")
def books_cover(
    ip_id: str,
    book_id: str,
    download: bool = Query(default=False),
) -> FileResponse:
    """图书封面：下载后可直接作为博客/播客封面使用。"""
    try:
        info = cover_info(ip_id, book_id)
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if info is None:
        raise HTTPException(status_code=404, detail="该书暂无封面图片")
    filename = info["filename"]
    if download:
        try:
            title = load_book(ip_id, book_id).get("title") or book_id
        except (BookImportError, FileNotFoundError, OSError):
            title = book_id
        safe_title = re.sub(r"[^\w\-\u4e00-\u9fff]+", "-", title).strip("-") or book_id
        filename = f"{safe_title}-cover{Path(info['filename']).suffix or '.png'}"
    return FileResponse(
        info["path"],
        media_type=info["media_type"],
        filename=filename,
        headers={"Cache-Control": "private, max-age=60"},
    )


@app.get("/api/books/{ip_id}/{book_id}/export.zip")
def books_export_zip(ip_id: str, book_id: str) -> FileResponse:
    """打包已产出的章节音频 + 书籍元数据，便于一次性取走。"""
    try:
        detail = book_detail(ip_id, book_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BookImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audio_files: list[tuple[str, Path]] = []
    for ch in detail.get("chapters") or []:
        raw = ch.get("audio_path") or ""
        if not raw:
            continue
        audio = Path(raw)
        if audio.is_file():
            audio_files.append((audio.name, audio))
    if not audio_files:
        raise HTTPException(status_code=404, detail="尚未产出任何章节音频")

    fd, tmp_name = tempfile.mkstemp(prefix="vip-book-", suffix=".zip")
    os.close(fd)
    Path(tmp_name).unlink(missing_ok=True)
    try:
        with zipfile.ZipFile(tmp_name, "w", zipfile.ZIP_DEFLATED) as zf:
            for arcname, path in audio_files:
                zf.write(path, arcname=arcname)
            try:
                cover = cover_info(ip_id, book_id)
            except BookImportError:
                cover = None
            if cover is not None:
                zf.write(cover["path"], arcname=cover["filename"])
            zf.writestr(
                "book.json",
                json.dumps(detail, ensure_ascii=False, indent=2),
            )
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise

    def _cleanup() -> None:
        try:
            Path(tmp_name).unlink(missing_ok=True)
        except OSError:
            pass

    safe_title = re.sub(r"[^\w\-\u4e00-\u9fff]+", "-", detail.get("title") or book_id)
    return FileResponse(
        tmp_name,
        media_type="application/zip",
        filename=f"{safe_title.strip('-') or book_id}.zip",
        background=BackgroundTask(_cleanup),
    )


@app.post("/api/compose", response_model=ComposeResponse)
def compose_text(req: ComposeRequest) -> ComposeResponse:
    """粘贴文本直接入队合成（工厂页主路径）。"""
    ip_id = _require_ip(req.ip_id)
    body = (req.text or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="请输入要朗读的文本")
    if len(body) > _COMPOSE_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"文本过长（最多 {_COMPOSE_MAX_CHARS} 字）",
        )
    ambient_value = _ambient_arg(req.ambient)
    title = _compose_title(body, req.title)
    dest_dir = UPLOAD_DIR / ip_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / _compose_filename(title)
    _write_compose_manuscript(
        dest=dest,
        title=title,
        body=body,
        rights_kind=req.default_rights_kind or "original",
        rights_source=req.default_rights_source or "工厂页口述",
    )
    try:
        job = enqueue_produce(
            ip_id=ip_id,
            manuscript_path=str(dest),
            tts_provider=req.tts_provider,
            ambient=ambient_value,
            voice_id=req.voice_id,
            reading_style=req.reading_style,
            default_rights_kind=req.default_rights_kind or "original",
            default_rights_source=req.default_rights_source or "工厂页口述",
        )
    except job_store.DuplicateActiveJobError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except job_store.QueueLimitError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    return ComposeResponse(
        ok=True,
        ip_id=ip_id,
        job_id=job["id"],
        manuscript_path=str(dest),
        title=title,
        message="已入队，合成完成后可试听",
    )


@app.post("/api/jobs/produce", response_model=ProduceJobAccepted)
def produce_job(req: ProduceRequest) -> ProduceJobAccepted:
    ip_id = _require_ip(req.ip_id)
    path = _resolve_path(req.manuscript_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文稿不存在")
    ambient_value = _ambient_arg(req.ambient)
    book_id = (req.book_id or "").strip() or infer_book_id(
        ip_id=ip_id, manuscript_path=str(path)
    )
    try:
        job = enqueue_produce(
            ip_id=ip_id,
            manuscript_path=str(path),
            tts_provider=req.tts_provider,
            ambient=ambient_value,
            voice_id=req.voice_id,
            reading_style=req.reading_style,
            default_rights_kind=req.default_rights_kind,
            default_rights_source=req.default_rights_source,
            book_id=book_id or None,
        )
    except job_store.DuplicateActiveJobError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except job_store.QueueLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    return ProduceJobAccepted(
        job_id=job["id"],
        status="queued",
        trace_id=job.get("trace_id") or get_trace_id(),
    )


@app.post("/api/jobs/produce-batch", response_model=ProduceBatchResponse)
def produce_batch(req: ProduceBatchRequest) -> ProduceBatchResponse:
    ip_id = _require_ip(req.ip_id)
    paths = [_resolve_path(p) for p in req.manuscript_paths]
    directory = _resolve_path(req.manuscript_dir) if req.manuscript_dir else None
    if not paths and directory is None:
        raise HTTPException(status_code=400, detail="需要 manuscript_dir 或 manuscript_paths")
    ambient_value = _ambient_arg(req.ambient)
    try:
        result = enqueue_batch(
            ip_id=ip_id,
            manuscript_dir=directory,
            manuscript_paths=paths or None,
            tts_provider=req.tts_provider,
            ambient=ambient_value,
            voice_id=req.voice_id,
            reading_style=req.reading_style,
            force=req.force,
            default_rights_kind=req.default_rights_kind,
            default_rights_source=req.default_rights_source,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ProduceBatchResponse(**result)


@app.get("/api/jobs", response_model=JobListResponse)
def list_produce_jobs(
    status: str | None = Query(default=None),
    ip_id: str | None = Query(default=None),
    book_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> JobListResponse:
    rows = job_store.list_jobs(
        status=status,
        ip_id=ip_id,
        book_id=book_id,
        limit=limit,
        offset=offset,
    )
    overview = job_store.jobs_overview(
        status=status, ip_id=ip_id, book_id=book_id
    )
    summary = JobSummary(
        queued=overview["queued"],
        running=overview["running"],
        succeeded=overview["succeeded"],
        failed=overview["failed"],
        retrying=overview["retrying"],
        total=overview["total"],
    )
    return JobListResponse(
        jobs=[_job_response(r) for r in rows],
        total=overview["filtered_total"],
        offset=offset,
        limit=limit,
        summary=summary,
    )


@app.post("/api/jobs/cleanup")
def cleanup_produce_jobs(req: JobCleanupRequest) -> dict:
    """清理历史任务记录或取消排队任务；正在合成的任务不会被中断。"""
    ip_id = (req.ip_id or "").strip() or None
    book_id = (req.book_id or "").strip() or None
    if req.mode == "cancel_queued":
        removed = job_store.cancel_queued_jobs(ip_id=ip_id, book_id=book_id)
        return {"ok": True, "mode": req.mode, "affected": removed}
    statuses = {
        "finished": ("succeeded", "failed"),
        "failed": ("failed",),
        "succeeded": ("succeeded",),
    }[req.mode]
    removed = job_store.cleanup_jobs(
        statuses=statuses, ip_id=ip_id, book_id=book_id
    )
    return {"ok": True, "mode": req.mode, "affected": removed}


@app.get("/api/jobs/{job_id}", response_model=JobStatusResponse)
def get_produce_job(job_id: str) -> JobStatusResponse:
    row = job_store.get_job(job_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {job_id}")
    return _job_response(row)


@app.get("/api/guide", response_class=PlainTextResponse)
def guide_text() -> str:
    return GUIDE_TEXT + "\n"


_static = BASE_DIR / "static"
_tasks_page = _static / "tasks.html"
if _tasks_page.is_file():

    @app.get("/tasks", include_in_schema=False)
    def tasks_page() -> FileResponse:
        return FileResponse(_tasks_page)

if _static.is_dir():
    app.mount("/", StaticFiles(directory=_static, html=True), name="static")
