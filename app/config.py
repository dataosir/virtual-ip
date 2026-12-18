from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# 默认不覆盖真实环境变量（12-factor）；本地需要 .env 覆盖 shell 时设 DOTENV_OVERRIDE=1
_DOTENV_OVERRIDE = (os.getenv("DOTENV_OVERRIDE") or "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
load_dotenv(override=_DOTENV_OVERRIDE)

APP_ENV = (os.getenv("APP_ENV") or os.getenv("VIP_ENV") or "development").strip().lower()


def is_production() -> bool:
    return APP_ENV in {"production", "prod"}

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / os.getenv("DATA_DIR", "data")
EXPORT_DIR = BASE_DIR / os.getenv("EXPORT_DIR", "data/exports")
UPLOAD_DIR = BASE_DIR / os.getenv("UPLOAD_DIR", "data/uploads")
VOICE_PREVIEW_DIR = DATA_DIR / "voice_previews"
IP_DIR = BASE_DIR / os.getenv("IP_DIR", "ips")
SAMPLE_CONTENT_DIR = BASE_DIR / os.getenv("SAMPLE_CONTENT_DIR", "sample-content")

# 页面可选 edge 音色（不克隆真人；仅微软目录公开合成音；常用普通话/方言/港台）
TTS_VOICE_CHOICES: tuple[str, ...] = (
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-YunjianNeural",
    "zh-CN-YunyangNeural",
    "zh-CN-YunxiaNeural",
    "zh-CN-liaoning-XiaobeiNeural",
    "zh-CN-shaanxi-XiaoniNeural",
    "zh-TW-HsiaoChenNeural",
    "zh-TW-HsiaoYuNeural",
    "zh-TW-YunJheNeural",
    "zh-HK-HiuGaaiNeural",
    "zh-HK-HiuMaanNeural",
    "zh-HK-WanLungNeural",
)
TTS_VOICE_LABELS: dict[str, str] = {
    "zh-CN-XiaoxiaoNeural": "晓晓 · 温柔女声（默认）",
    "zh-CN-XiaoyiNeural": "晓伊 · 清甜女声",
    "zh-CN-YunxiNeural": "云希 · 清爽男声",
    "zh-CN-YunjianNeural": "云健 · 沉稳男声",
    "zh-CN-YunyangNeural": "云扬 · 播音男声",
    "zh-CN-YunxiaNeural": "云夏 · 少年音",
    "zh-CN-liaoning-XiaobeiNeural": "晓北 · 东北女声",
    "zh-CN-shaanxi-XiaoniNeural": "晓妮 · 陕西女声",
    "zh-TW-HsiaoChenNeural": "晓臻 · 台湾女声",
    "zh-TW-HsiaoYuNeural": "晓雨 · 台湾女声",
    "zh-TW-YunJheNeural": "云哲 · 台湾男声",
    "zh-HK-HiuGaaiNeural": "晓佳 · 粤语女声",
    "zh-HK-HiuMaanNeural": "晓曼 · 粤语女声",
    "zh-HK-WanLungNeural": "云龙 · 粤语男声",
}

# TTS：edge（默认，无 GPU）| qwen（阿里云百炼 Qwen-TTS）| cosyvoice（自托管 HTTP）| mock
TTS_PROVIDER = (os.getenv("TTS_PROVIDER") or "edge").strip().lower()
# 主引擎失败时降级（空=不降级）。例：cosyvoice → edge
TTS_FALLBACK = (os.getenv("TTS_FALLBACK") or "").strip().lower()
TTS_VOICE = os.getenv("TTS_VOICE", "zh-CN-XiaoxiaoNeural").strip()
TTS_RATE = os.getenv("TTS_RATE", "+0%").strip() or "+0%"
TTS_PITCH = os.getenv("TTS_PITCH", "+0Hz").strip() or "+0Hz"

# 阿里云百炼 Qwen-TTS（qwen3-tts-flash）；DASHSCOPE_API_KEY 为官方惯用名
QWEN_TTS_API_KEY = (
    os.getenv("QWEN_TTS_API_KEY") or os.getenv("DASHSCOPE_API_KEY") or ""
).strip()
QWEN_TTS_BASE_URL = (
    os.getenv("QWEN_TTS_BASE_URL") or "https://dashscope.aliyuncs.com/api/v1"
).strip().rstrip("/")
QWEN_TTS_MODEL = (os.getenv("QWEN_TTS_MODEL") or "qwen3-tts-flash").strip()
QWEN_TTS_VOICE = (os.getenv("QWEN_TTS_VOICE") or "Cherry").strip()
QWEN_TTS_LANGUAGE = (os.getenv("QWEN_TTS_LANGUAGE") or "Chinese").strip()
QWEN_TTS_TIMEOUT_SEC = float(os.getenv("QWEN_TTS_TIMEOUT_SEC", "60"))
# 页面可选音色（qwen3-tts-flash 系统音色子集；完整列表见百炼音色文档）
QWEN_TTS_VOICE_CHOICES: tuple[str, ...] = (
    "Cherry",
    "Serena",
    "Ethan",
    "Chelsie",
    "Momo",
    "Vivian",
    "Moon",
    "Maia",
    "Kai",
    "Jennifer",
    "Katerina",
    "Elias",
    "Neil",
    "Seren",
)

# Qwen 音色设计 / 复刻（voice-enrollment）；音色创建时绑定 target_model，合成必须用同一模型
QWEN_VOICE_TARGET_MODEL = (
    os.getenv("QWEN_VOICE_TARGET_MODEL") or "qwen-audio-3.1-tts-flash"
).strip()
QWEN_VOICE_PREFIX = (os.getenv("QWEN_VOICE_PREFIX") or "vip").strip()
QWEN_VOICE_POLL_TIMEOUT_SEC = float(os.getenv("QWEN_VOICE_POLL_TIMEOUT_SEC", "30"))
QWEN_VOICE_POLL_INTERVAL_SEC = float(
    os.getenv("QWEN_VOICE_POLL_INTERVAL_SEC", "1")
)

# CosyVoice 自托管 sidecar（官方 FastAPI；VIP 不内嵌权重）
COSYVOICE_URL = (os.getenv("COSYVOICE_URL") or "").strip().rstrip("/")
COSYVOICE_ENDPOINT = (os.getenv("COSYVOICE_ENDPOINT") or "/inference_instruct2").strip()
# 自有/授权参考干声（相对仓库根或绝对路径）；禁止明星声纹
COSYVOICE_REF_WAV = (os.getenv("COSYVOICE_REF_WAV") or "").strip()
COSYVOICE_INSTRUCT = (
    os.getenv("COSYVOICE_INSTRUCT")
    or "用年轻女生温柔好听的声音慢慢朗读，像贴耳轻声说话，自然有起伏，带一点笑意，不要播音腔"
).strip()
COSYVOICE_SAMPLE_RATE = int(os.getenv("COSYVOICE_SAMPLE_RATE", "24000"))
COSYVOICE_TIMEOUT_SEC = float(os.getenv("COSYVOICE_TIMEOUT_SEC", "120"))

# 异步任务失败重试：最多重试次数与随机延迟区间（秒）
JOB_MAX_RETRIES = int(os.getenv("JOB_MAX_RETRIES", "3"))
JOB_RETRY_BASE_SECONDS = float(os.getenv("JOB_RETRY_BASE_SECONDS", "15"))
JOB_RETRY_MAX_SECONDS = float(os.getenv("JOB_RETRY_MAX_SECONDS", "300"))

# Worker 可靠性：并行数、队列上限、心跳/租约判定、优雅停机、ffmpeg 超时
JOB_WORKER_COUNT = max(1, min(16, int(os.getenv("JOB_WORKER_COUNT", "4"))))
JOB_QUEUE_MAX_ACTIVE = max(0, int(os.getenv("JOB_QUEUE_MAX_ACTIVE", "200")))
JOB_QUEUE_MAX_ACTIVE_PER_IP = max(0, int(os.getenv("JOB_QUEUE_MAX_ACTIVE_PER_IP", "100")))
JOB_HEARTBEAT_INTERVAL_SECONDS = max(1, int(os.getenv("JOB_HEARTBEAT_INTERVAL_SECONDS", "15")))
JOB_STALE_RUNNING_SECONDS = max(60, int(os.getenv("JOB_STALE_RUNNING_SECONDS", "180")))
JOB_SWEEP_INTERVAL_SECONDS = max(5, int(os.getenv("JOB_SWEEP_INTERVAL_SECONDS", "20")))
WORKER_SHUTDOWN_TIMEOUT_SECONDS = float(
    os.getenv("WORKER_SHUTDOWN_TIMEOUT_SECONDS", "30")
)
FFMPEG_TIMEOUT_SECONDS = max(10, int(os.getenv("FFMPEG_TIMEOUT_SECONDS", "600")))

# 段落切分停顿（edge 无 SSML break，靠切段+静音；见 docs/tech/PROSODY.md）
TTS_PROSODY_ENABLED = os.getenv("TTS_PROSODY_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
}
TTS_PAUSE_SENTENCE_MS = int(os.getenv("TTS_PAUSE_SENTENCE_MS", "380"))
TTS_PAUSE_PARAGRAPH_MS = int(os.getenv("TTS_PAUSE_PARAGRAPH_MS", "700"))
TTS_PAUSE_DISCLOSURE_MS = int(os.getenv("TTS_PAUSE_DISCLOSURE_MS", "550"))

# 段内短句合并与章节内并发合成：减少 edge/qwen 网络往返次数
TTS_SEGMENT_CHUNK_CHARS = max(120, min(2000, int(os.getenv("TTS_SEGMENT_CHUNK_CHARS", "560"))))
TTS_SEGMENT_PAUSE_SPLIT_MS = max(0, int(os.getenv("TTS_SEGMENT_PAUSE_SPLIT_MS", "550")))
TTS_SEGMENT_CONCURRENCY = max(1, min(16, int(os.getenv("TTS_SEGMENT_CONCURRENCY", "3"))))
# 自适应并发：成功且不慢时逐步加一，失败时减半，范围限制在 [MIN, MAX]
TTS_SEGMENT_CONCURRENCY_MIN = max(
    1, min(TTS_SEGMENT_CONCURRENCY, int(os.getenv("TTS_SEGMENT_CONCURRENCY_MIN", "1")))
)
TTS_SEGMENT_CONCURRENCY_MAX = max(
    TTS_SEGMENT_CONCURRENCY,
    min(16, int(os.getenv("TTS_SEGMENT_CONCURRENCY_MAX", "8"))),
)
TTS_ADAPTIVE_CONCURRENCY = os.getenv("TTS_ADAPTIVE_CONCURRENCY", "true").lower() in {
    "1",
    "true",
    "yes",
    "on",
}

# 分段音频缓存：跨重试/微调/重新解析复用已合成片段（key 含引擎、音色与文本）
TTS_CACHE_ENABLED = os.getenv("TTS_CACHE_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
_tts_cache_dir_env = (os.getenv("TTS_CACHE_DIR") or "").strip()
if _tts_cache_dir_env:
    _tts_cache_dir = Path(_tts_cache_dir_env)
    TTS_CACHE_DIR = (
        _tts_cache_dir if _tts_cache_dir.is_absolute() else BASE_DIR / _tts_cache_dir
    )
else:
    TTS_CACHE_DIR = DATA_DIR / "tts_cache"
TTS_CACHE_MAX_MB = max(0, int(os.getenv("TTS_CACHE_MAX_MB", "2048")))
TTS_CACHE_TTL_DAYS = max(0, int(os.getenv("TTS_CACHE_TTL_DAYS", "30")))

# 气口混音（自有合成 breath，非声纹；需 ffmpeg）
TTS_BREATH_ENABLED = os.getenv("TTS_BREATH_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
}
TTS_BREATH_ASSET = (os.getenv("TTS_BREATH_ASSET") or "").strip()
TTS_BREATH_MIN_PAUSE_MS = int(os.getenv("TTS_BREATH_MIN_PAUSE_MS", "300"))
TTS_BREATH_EVERY_N = max(1, int(os.getenv("TTS_BREATH_EVERY_N", "2")))
TTS_BREATH_VOLUME = float(os.getenv("TTS_BREATH_VOLUME", "0.22"))

# 环境白噪音（程序合成，非第三方录音；默认轻雨声，低音量 + 旁链闪避不抢人声）
TTS_AMBIENT_ENABLED = os.getenv("TTS_AMBIENT_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
TTS_AMBIENT_DEFAULT = (os.getenv("TTS_AMBIENT_DEFAULT") or "rain").strip().lower()
# 0.04~0.08 之间较自然；硬上限 0.12，避免盖过朗读
TTS_AMBIENT_VOLUME = float(os.getenv("TTS_AMBIENT_VOLUME", "0.06"))
TTS_AMBIENT_CHOICES: tuple[tuple[str, str], ...] = (
    ("rain", "细雨"),
    ("heavy_rain", "大雨"),
    ("wind", "微风"),
    ("ocean", "海浪"),
    ("stream", "溪流"),
    ("fire", "篝火"),
    ("white", "白噪音"),
    ("off", "关闭"),
)

AI_DISCLOSURE_ENABLED = os.getenv("AI_DISCLOSURE_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
}
AI_DISCLOSURE_TEXT = (
    os.getenv("AI_DISCLOSURE_TEXT") or "本节目由 AI 合成，数字人朗读。"
).strip()

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8091"))

# 迁移期访问鉴权（统一登录中心落地前；见 docs/tech/LOGIN_CENTER_PLAN.md）
# 配置 API_AUTH_TOKEN 后自动启用；API_AUTH_REQUIRED=1 时即使未配令牌也强制拒绝
API_AUTH_TOKEN = (os.getenv("API_AUTH_TOKEN") or os.getenv("VIP_AUTH_TOKEN") or "").strip()
# 可选：独立管理员令牌（敏感/高成本操作：音色删除/设计/复刻）；未配置时沿用 API_AUTH_TOKEN
API_ADMIN_TOKEN = (os.getenv("API_ADMIN_TOKEN") or "").strip()
API_AUTH_REQUIRED = os.getenv("API_AUTH_REQUIRED", "0").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
API_AUTH_COOKIE_NAME = (os.getenv("API_AUTH_COOKIE_NAME") or "vip_session").strip() or "vip_session"
API_AUTH_COOKIE_TTL_SECONDS = max(
    300, int(os.getenv("API_AUTH_COOKIE_TTL_SECONDS", str(7 * 24 * 3600)))
)
API_AUTH_COOKIE_SECURE = os.getenv("API_AUTH_COOKIE_SECURE", "0").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
# 文档默认关闭；本地需要 /docs 时显式 ENABLE_DOCS=1
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "0").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

# 限流（按客户端 + 凭证指纹；内存滑窗，多实例部署需换共享存储）
RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "1").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
RATE_LIMIT_GENERAL_PER_MINUTE = max(1, int(os.getenv("RATE_LIMIT_GENERAL_PER_MINUTE", "600")))
RATE_LIMIT_EXPENSIVE_PER_MINUTE = max(
    1, int(os.getenv("RATE_LIMIT_EXPENSIVE_PER_MINUTE", "120"))
)

# 每日 TTS 字符预算（0 = 不限制；付费引擎给保守默认值）
TTS_DAILY_CHAR_LIMITS = {
    "edge": max(0, int(os.getenv("EDGE_DAILY_CHAR_LIMIT", "10000000"))),
    "qwen": max(0, int(os.getenv("QWEN_DAILY_CHAR_LIMIT", "200000"))),
    "cosyvoice": max(0, int(os.getenv("COSYVOICE_DAILY_CHAR_LIMIT", "200000"))),
    "mock": max(0, int(os.getenv("MOCK_DAILY_CHAR_LIMIT", "0"))),
}

# 上传/请求体/外部响应硬上限
MAX_UPLOAD_FILES = max(1, int(os.getenv("MAX_UPLOAD_FILES", "50")))
MAX_UPLOAD_TOTAL_BYTES = max(
    1024 * 1024, int(float(os.getenv("MAX_UPLOAD_TOTAL_MB", "200")) * 1024 * 1024)
)
MAX_REQUEST_BODY_BYTES = max(
    1024, int(float(os.getenv("MAX_REQUEST_BODY_MB", "2")) * 1024 * 1024)
)
MAX_PROVIDER_AUDIO_BYTES = max(
    1024 * 1024,
    int(float(os.getenv("MAX_PROVIDER_AUDIO_MB", "30")) * 1024 * 1024),
)
MAX_VOICE_PREVIEW_BYTES = max(
    1024 * 1024,
    int(float(os.getenv("MAX_VOICE_PREVIEW_MB", "5")) * 1024 * 1024),
)
MAX_BOOK_COVER_BYTES = max(
    1024 * 1024,
    int(float(os.getenv("MAX_BOOK_COVER_MB", "8")) * 1024 * 1024),
)

# 额外允许的文稿根目录（逗号分隔，相对仓库根或绝对路径）
MANUSCRIPT_EXTRA_ROOTS = tuple(
    Path(item.strip())
    for item in os.getenv("MANUSCRIPT_EXTRA_ROOTS", "").split(",")
    if item.strip()
)

# 文本权利：允许的 rights.kind
ALLOWED_RIGHTS = frozenset({"original", "public_domain", "licensed"})
BLOCKED_RIGHTS = frozenset({"unauthorized", "unknown", ""})


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    VOICE_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    IP_DIR.mkdir(parents=True, exist_ok=True)
