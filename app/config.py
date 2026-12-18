from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# 项目 .env 覆盖壳里残留的 TTS_* 等，避免开发机环境变量盖住本仓配置
load_dotenv(override=True)

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / os.getenv("DATA_DIR", "data")
EXPORT_DIR = BASE_DIR / os.getenv("EXPORT_DIR", "data/exports")
UPLOAD_DIR = BASE_DIR / os.getenv("UPLOAD_DIR", "data/uploads")
VOICE_PREVIEW_DIR = DATA_DIR / "voice_previews"
IP_DIR = BASE_DIR / os.getenv("IP_DIR", "ips")
SAMPLE_CONTENT_DIR = BASE_DIR / os.getenv("SAMPLE_CONTENT_DIR", "sample-content")

# 页面可选 edge 音色（不克隆真人；仅微软目录公开合成音；女声优先）
TTS_VOICE_CHOICES: tuple[str, ...] = (
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-YunyangNeural",
    "zh-CN-YunjianNeural",
)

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

# 韵律停顿（edge 无 SSML break，靠切段+静音；见 docs/tech/PROSODY.md）
TTS_PROSODY_ENABLED = os.getenv("TTS_PROSODY_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
}
TTS_PAUSE_SENTENCE_MS = int(os.getenv("TTS_PAUSE_SENTENCE_MS", "380"))
TTS_PAUSE_PARAGRAPH_MS = int(os.getenv("TTS_PAUSE_PARAGRAPH_MS", "700"))
TTS_PAUSE_DISCLOSURE_MS = int(os.getenv("TTS_PAUSE_DISCLOSURE_MS", "550"))

# 气口混音（自有合成 breath，非声纹；需 ffmpeg）
TTS_BREATH_ENABLED = os.getenv("TTS_BREATH_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
}
TTS_BREATH_ASSET = (os.getenv("TTS_BREATH_ASSET") or "").strip()
TTS_BREATH_MIN_PAUSE_MS = int(os.getenv("TTS_BREATH_MIN_PAUSE_MS", "550"))
TTS_BREATH_EVERY_N = max(1, int(os.getenv("TTS_BREATH_EVERY_N", "2")))
TTS_BREATH_VOLUME = float(os.getenv("TTS_BREATH_VOLUME", "0.18"))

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
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "1").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

# 上传限制
MAX_UPLOAD_FILES = max(1, int(os.getenv("MAX_UPLOAD_FILES", "50")))
MAX_UPLOAD_TOTAL_BYTES = max(
    1024 * 1024, int(float(os.getenv("MAX_UPLOAD_TOTAL_MB", "200")) * 1024 * 1024)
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
