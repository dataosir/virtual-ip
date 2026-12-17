"""可插拔 TTS：mock | edge | qwen（阿里百炼）| cosyvoice（后续 azure 等同此注册）。"""

from __future__ import annotations

import logging

from app.config import TTS_FALLBACK, TTS_PROVIDER
from app.services.tts_providers.base import SynthesizeRequest, TtsProvider
from app.services.tts_providers.cosyvoice import CosyVoiceProvider
from app.services.tts_providers.edge import EdgeProvider
from app.services.tts_providers.mock import MockProvider
from app.services.tts_providers.qwen import QwenTtsProvider

logger = logging.getLogger(__name__)

_REGISTRY: dict[str, TtsProvider] = {
    "mock": MockProvider(),
    "edge": EdgeProvider(),
    "qwen": QwenTtsProvider(),
    "cosyvoice": CosyVoiceProvider(),
}


def list_provider_names() -> list[str]:
    return sorted(_REGISTRY.keys())


def get_provider(name: str | None = None) -> TtsProvider:
    key = (name or TTS_PROVIDER or "edge").strip().lower()
    if key not in _REGISTRY:
        raise ValueError(f"不支持的 TTS_PROVIDER: {key}（可选: {', '.join(list_provider_names())}）")
    return _REGISTRY[key]


def resolve_provider_chain(name: str | None = None) -> list[TtsProvider]:
    """主引擎 + 可选降级（如 cosyvoice → edge）。"""
    primary = get_provider(name)
    chain = [primary]
    fb = (TTS_FALLBACK or "").strip().lower()
    if fb and fb != primary.name and fb in _REGISTRY:
        chain.append(_REGISTRY[fb])
    return chain


def provider_status() -> dict:
    """供 health：配置态，不强制远程探活。"""
    from app.config import (
        COSYVOICE_REF_WAV,
        COSYVOICE_URL,
        QWEN_TTS_BASE_URL,
        QWEN_TTS_MODEL,
        QWEN_TTS_VOICE,
        QWEN_VOICE_PREFIX,
        QWEN_VOICE_TARGET_MODEL,
    )
    from app.services.tts_providers.cosyvoice import probe_reachable

    cosy = _REGISTRY["cosyvoice"]
    assert isinstance(cosy, CosyVoiceProvider)
    ref = cosy.resolve_ref(None)
    url_ok = bool((COSYVOICE_URL or "").strip())
    qwen = _REGISTRY["qwen"]
    assert isinstance(qwen, QwenTtsProvider)
    return {
        "active": (TTS_PROVIDER or "edge").strip().lower(),
        "fallback": (TTS_FALLBACK or "").strip().lower() or None,
        "available": {n: p.available() for n, p in _REGISTRY.items()},
        "qwen": {
            "api_key_configured": qwen.available(),
            "base_url": QWEN_TTS_BASE_URL,
            "model": QWEN_TTS_MODEL,
            "voice": QWEN_TTS_VOICE,
            "voice_target_model": QWEN_VOICE_TARGET_MODEL,
            "voice_prefix": QWEN_VOICE_PREFIX,
        },
        "cosyvoice": {
            "url_configured": url_ok,
            "ref_wav": str(ref) if ref else (COSYVOICE_REF_WAV or None),
            "ref_ready": bool(ref),
            "configured": bool(cosy.available()),
            "reachable": probe_reachable() if url_ok else False,
        },
    }


__all__ = [
    "SynthesizeRequest",
    "TtsProvider",
    "get_provider",
    "list_provider_names",
    "provider_status",
    "resolve_provider_chain",
]
