from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.models.domain import EPISODE_STATUSES, EpisodeStatus


class AuthStatusResponse(BaseModel):
    auth_required: bool = False
    authenticated: bool = True
    login_configured: bool = False


class AuthLoginRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=512)


class JobCounts(BaseModel):
    queued: int = 0
    running: int = 0
    succeeded: int = 0
    failed: int = 0


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    tts_provider: str = ""
    jobs: JobCounts = Field(default_factory=JobCounts)
    workers: int = 0
    worker_target: int = 0
    ffmpeg_available: bool = False
    breath_enabled: bool = False
    ambient_enabled: bool = False
    ambient_choices: list[dict[str, str]] = Field(default_factory=list)
    voices: list[str] = Field(default_factory=list)
    voice_choices: list[dict[str, str]] = Field(default_factory=list)
    reading_presets: list[dict[str, str]] = Field(default_factory=list)
    tts_providers: list[str] = Field(default_factory=list)
    tts: dict = Field(default_factory=dict)


class ProduceRequest(BaseModel):
    ip_id: str = Field(..., description="ips/<id>.yaml 中的 IP id")
    manuscript_path: str = Field(
        ..., description="相对仓库根或绝对路径的文稿 Markdown"
    )
    tts_provider: str | None = Field(
        default=None, description="覆盖 TTS_PROVIDER：edge | cosyvoice | mock"
    )
    ambient: str | None = Field(
        default=None,
        description="环境白噪音：rain | wind | off；空则用服务端默认（轻雨声）",
    )
    voice_id: str | None = Field(
        default=None, description="覆盖音色（edge 公开合成音，非声纹克隆）"
    )
    reading_style: str | None = Field(
        default=None,
        description="朗读预设 id（见 /api/health 的 reading_presets）；空则用 IP YAML",
    )
    default_rights_kind: str | None = Field(
        default=None, description="文稿无 rights 时默认 kind"
    )
    default_rights_source: str | None = Field(
        default=None, description="文稿无 rights 时默认 source"
    )
    book_id: str | None = Field(
        default=None, description="所属书籍 ID（重试章节时用于关联任务；空则自动推断）"
    )


class ProduceBatchRequest(BaseModel):
    ip_id: str
    manuscript_dir: str | None = None
    manuscript_paths: list[str] = Field(default_factory=list)
    tts_provider: str | None = None
    ambient: str | None = None
    voice_id: str | None = None
    reading_style: str | None = None
    force: bool = False
    default_rights_kind: str | None = None
    default_rights_source: str | None = None


class ProduceBatchResponse(BaseModel):
    ok: bool
    ip_id: str
    queued: list[dict] = Field(default_factory=list)
    skipped: list[dict] = Field(default_factory=list)
    queued_count: int = 0
    skipped_count: int = 0


class UploadResponse(BaseModel):
    ok: bool
    ip_id: str
    saved: list[dict] = Field(default_factory=list)
    message: str = ""


class ComposeRequest(BaseModel):
    """工厂页直接粘贴文本 → 落盘文稿并异步入队。"""

    ip_id: str
    text: str = Field(..., min_length=1, description="口播正文")
    title: str | None = Field(default=None, description="可选标题；默认取正文首行或「口述」")
    tts_provider: str | None = None
    ambient: str | None = None
    voice_id: str | None = None
    reading_style: str | None = None
    default_rights_kind: str | None = "original"
    default_rights_source: str | None = "工厂页口述"


class ComposeResponse(BaseModel):
    ok: bool
    ip_id: str
    job_id: str
    manuscript_path: str
    title: str
    message: str = ""


class PreviewRequest(BaseModel):
    """合成前短片试听（截断正文，不入队）。"""

    ip_id: str
    text: str = Field(..., min_length=1)
    voice_id: str | None = None
    reading_style: str | None = None
    ambient: str | None = None
    tts_provider: str | None = Field(
        default=None,
        description="默认 edge（快）；一般不必传",
    )


class ProduceResponse(BaseModel):
    ok: bool
    ip_id: str
    episode_id: str
    title: str
    export_dir: str
    audio_path: str
    upload_guide_path: str
    disclosure: str
    rights_kind: str
    status: EpisodeStatus = "produced"
    message: str = ""


class ProduceJobAccepted(BaseModel):
    job_id: str
    status: Literal["queued"] = "queued"
    trace_id: str = ""


class JobStatusResponse(BaseModel):
    job_id: str
    ip_id: str
    manuscript_path: str
    tts_provider: str = ""
    ambient: str = ""
    voice_id: str = ""
    reading_style: str = ""
    book_id: str = ""
    default_rights_kind: str = ""
    default_rights_source: str = ""
    status: Literal["queued", "running", "succeeded", "failed"]
    error: str = ""
    episode_id: str = ""
    title: str = ""
    audio_path: str = ""
    export_dir: str = ""
    upload_guide_path: str = ""
    created_at: str = ""
    updated_at: str = ""
    started_at: str = ""
    finished_at: str = ""
    trace_id: str = ""
    retry_count: int = 0
    max_retries: int = 3
    next_retry_at: str = ""


class JobSummary(BaseModel):
    queued: int = 0
    running: int = 0
    succeeded: int = 0
    failed: int = 0
    retrying: int = 0
    total: int = 0


class JobListResponse(BaseModel):
    jobs: list[JobStatusResponse] = Field(default_factory=list)
    total: int = 0
    offset: int = 0
    limit: int = 50
    summary: JobSummary = Field(default_factory=JobSummary)


class JobCleanupRequest(BaseModel):
    mode: Literal["finished", "failed", "succeeded", "cancel_queued"] = "finished"
    ip_id: str | None = None
    book_id: str | None = None


class BookChapterUpdate(BaseModel):
    episode_id: str = Field(..., min_length=1, max_length=160)
    title: str = Field(..., min_length=1, max_length=200)


class BookChapterContentRequest(BaseModel):
    content: str = Field(..., max_length=10_000_000)


class BookUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    chapters: list[BookChapterUpdate] | None = None


class BookEnqueueRequest(BaseModel):
    tts_provider: str | None = None
    ambient: str | None = None
    voice_id: str | None = None
    reading_style: str | None = None
    force: bool = False


class EpisodeSummary(BaseModel):
    ip_id: str
    episode_id: str
    title: str
    export_dir: str
    audio_path: str = ""
    rights_kind: str
    status: EpisodeStatus
    platform_url: str = ""
    created_at: str
    updated_at: str = ""


class EpisodeDetail(EpisodeSummary):
    meta_path: str = ""
    upload_guide_path: str = ""
    voice_id: str = ""
    disclosure: str = ""


class EpisodeListResponse(BaseModel):
    episodes: list[EpisodeSummary]


class StatusUpdateRequest(BaseModel):
    status: EpisodeStatus = Field(..., description="目标状态")
    platform_url: str | None = Field(
        default=None,
        description="迁移到 uploaded 时必填；其它状态可选覆盖",
    )


class StatusUpdateResponse(BaseModel):
    ok: bool
    episode: EpisodeDetail
    message: str = ""


class RightsCheckRequest(BaseModel):
    manuscript_path: str = Field(
        ..., description="相对仓库根或绝对路径的文稿 Markdown"
    )


class RightsCheckResponse(BaseModel):
    ok: bool
    reason: str
    episode_id: str = ""
    title: str = ""
    rights_kind: str = ""
    source: str = ""


class StatusCatalogResponse(BaseModel):
    statuses: list[str] = Field(default_factory=lambda: list(EPISODE_STATUSES))
    transitions: dict[str, list[str]]


RightsKindLiteral = Literal[
    "original", "public_domain", "licensed", "unauthorized", "unknown"
]


class QwenVoiceDesignRequest(BaseModel):
    voice_prompt: str = Field(..., min_length=1, max_length=500)
    preview_text: str = Field(..., min_length=15, max_length=200)
    target_model: str | None = None
    prefix: str | None = None
    language_hints: list[str] = Field(default_factory=lambda: ["zh"])
    sample_rate: Literal[16000, 24000, 48000] = 24000
    response_format: Literal["wav", "mp3", "pcm"] = "wav"
    wait: bool = True


class QwenVoiceCreateResponse(BaseModel):
    ok: bool = True
    voice_id: str
    target_model: str = ""
    status: str = ""
    ready: bool = False
    preview_audio_url: str = ""
    request_id: str = ""
    message: str = ""
