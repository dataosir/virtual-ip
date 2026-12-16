from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / os.getenv("DATA_DIR", "data")
EXPORT_DIR = BASE_DIR / os.getenv("EXPORT_DIR", "data/exports")
IP_DIR = BASE_DIR / os.getenv("IP_DIR", "ips")
SAMPLE_CONTENT_DIR = BASE_DIR / os.getenv("SAMPLE_CONTENT_DIR", "sample-content")

TTS_PROVIDER = (os.getenv("TTS_PROVIDER") or "edge").strip().lower()
TTS_VOICE = os.getenv("TTS_VOICE", "zh-CN-XiaoxiaoNeural").strip()
TTS_RATE = os.getenv("TTS_RATE", "+0%").strip() or "+0%"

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

# 文本权利：允许的 rights.kind
ALLOWED_RIGHTS = frozenset({"original", "public_domain", "licensed"})
BLOCKED_RIGHTS = frozenset({"unauthorized", "unknown", ""})


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    IP_DIR.mkdir(parents=True, exist_ok=True)
