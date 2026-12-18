"""阿里云百炼 Qwen 音色设计 / 声音复刻 HTTP API。

接口：POST {base}/services/audio/tts/customization
model=voice-enrollment；action=create_voice / list_voice / query_voice / delete_voice。
音色创建时绑定 target_model，后续合成必须使用同一模型。
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import (
    MAX_PROVIDER_AUDIO_BYTES,
    QWEN_TTS_API_KEY,
    QWEN_TTS_BASE_URL,
    QWEN_TTS_TIMEOUT_SEC,
    QWEN_VOICE_PREFIX,
    QWEN_VOICE_TARGET_MODEL,
)

_CUSTOMIZATION_PATH = "/services/audio/tts/customization"
_ENROLLMENT_MODEL = "voice-enrollment"
_RETRY_STATUSES = {429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3

_PREFIX_RE = re.compile(r"^[A-Za-z0-9]{1,10}$")
_AUDIO_MIME = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}
MAX_CLONE_AUDIO_BYTES = 10 * 1024 * 1024

# 音色 ID 以创建时的 target_model 开头（设计为 {target_model}-vd-{prefix}-{id}）
_CUSTOM_TARGET_MODELS: tuple[str, ...] = (
    "qwen-audio-3.1-tts-plus",
    "qwen-audio-3.1-tts-flash",
    "qwen-audio-3.0-tts-plus",
    "qwen-audio-3.0-tts-flash",
    "qwen-audio-3.1-realtime-plus",
    "qwen-audio-3.1-realtime-flash",
    "qwen-audio-3.0-realtime-plus",
    "qwen-audio-3.0-realtime-flash",
    "cosyvoice-v3.5-plus",
    "cosyvoice-v3.5-flash",
    "cosyvoice-v3-plus",
    "cosyvoice-v3-flash",
    "cosyvoice-v2",
)


class QwenVoiceError(RuntimeError):
    """远端调用失败（HTTP 错误、审核未通过等）。"""


class QwenVoiceValidationError(ValueError):
    """本地参数校验失败。"""


def infer_target_model(voice_id: str) -> str | None:
    voice = (voice_id or "").strip()
    for model in sorted(_CUSTOM_TARGET_MODELS, key=len, reverse=True):
        if voice.startswith(f"{model}-"):
            return model
    return None


def normalize_prefix(prefix: str | None) -> str:
    value = (prefix or QWEN_VOICE_PREFIX or "vip").strip()
    if not _PREFIX_RE.match(value):
        raise QwenVoiceValidationError(
            "音色前缀仅允许 1-10 位数字和英文字母（prefix）"
        )
    return value


def _normalize_language_hints(hints: list[str] | None) -> list[str] | None:
    if hints is None:
        return None
    cleaned = [str(h).strip() for h in hints if str(h).strip()]
    if not cleaned:
        return None
    if len(cleaned) != 1:
        raise QwenVoiceValidationError("language_hints 目前仅支持 1 个语言代码")
    return cleaned


def audio_bytes_to_data_uri(data: bytes, filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    mime = _AUDIO_MIME.get(ext)
    if not mime:
        raise QwenVoiceValidationError("参考音频仅支持 WAV / MP3 / M4A")
    if not data:
        raise QwenVoiceValidationError("参考音频为空")
    if len(data) > MAX_CLONE_AUDIO_BYTES:
        raise QwenVoiceValidationError("参考音频不能超过 10 MB")
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _validate_audio_source(source: str) -> str:
    value = (source or "").strip()
    if not value:
        raise QwenVoiceValidationError("缺少参考音频")
    if value.startswith("data:audio/"):
        return value
    if value.startswith("https://"):
        parsed = urlsplit(value)
        host = (parsed.hostname or "").strip().lower()
        if not host:
            raise QwenVoiceValidationError("audio_url 缺少主机名")
        if host == "localhost" or host.endswith(".local"):
            raise QwenVoiceValidationError("audio_url 不能指向本机/内网")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
        ):
            raise QwenVoiceValidationError("audio_url 不能指向本机/内网")
        return value
    raise QwenVoiceValidationError(
        "audio 需为公网 https URL 或 Base64 Data URI（data:audio/...;base64,...）"
    )


async def _post_action(
    input_payload: dict[str, Any],
    *,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    api_key = (QWEN_TTS_API_KEY or "").strip()
    if not api_key:
        raise QwenVoiceError(
            "未配置 DASHSCOPE_API_KEY / QWEN_TTS_API_KEY，无法调用 Qwen 音色服务"
        )
    url = f"{QWEN_TTS_BASE_URL.rstrip('/')}{_CUSTOMIZATION_PATH}"
    payload: dict[str, Any] = {
        "model": _ENROLLMENT_MODEL,
        "input": input_payload,
    }
    if parameters:
        payload["parameters"] = parameters
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    timeout = httpx.Timeout(QWEN_TTS_TIMEOUT_SEC)

    resp: httpx.Response | None = None
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code in _RETRY_STATUSES and attempt < _MAX_ATTEMPTS:
                    await asyncio.sleep(attempt)
                    continue
                break
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt >= _MAX_ATTEMPTS:
                    break
                await asyncio.sleep(attempt)
    if resp is None:
        raise QwenVoiceError(f"Qwen 音色服务请求失败 ({url}): {last_exc}")
    raw_content = getattr(resp, "content", None)
    if raw_content is not None and len(raw_content) > MAX_PROVIDER_AUDIO_BYTES:
        raise QwenVoiceError("Qwen 音色服务响应超过大小上限")

    try:
        data = resp.json()
    except ValueError as exc:
        raise QwenVoiceError(
            f"Qwen 音色服务返回非 JSON (HTTP {resp.status_code}): "
            f"{(resp.text or '')[:200]}"
        ) from exc

    if resp.status_code >= 400 or data.get("code") or data.get("status_code") not in (
        200,
        None,
    ):
        code = data.get("code") or data.get("status_code") or resp.status_code
        message = data.get("message") or (resp.text or "")[:200]
        request_id = data.get("request_id") or ""
        raise QwenVoiceError(
            f"Qwen 音色服务调用失败 code={code} request_id={request_id}: {message}"
        )
    return data if isinstance(data, dict) else {}


async def create_design_voice(
    *,
    voice_prompt: str,
    preview_text: str,
    target_model: str | None = None,
    prefix: str | None = None,
    language_hints: list[str] | None = None,
    sample_rate: int = 24000,
    response_format: str = "wav",
) -> dict[str, Any]:
    prompt = (voice_prompt or "").strip()
    preview = (preview_text or "").strip()
    if not prompt:
        raise QwenVoiceValidationError("voice_prompt 不能为空")
    if len(prompt) > 500:
        raise QwenVoiceValidationError("voice_prompt 最多 500 字符")
    if not (15 <= len(preview) <= 200):
        raise QwenVoiceValidationError("preview_text 长度需为 15-200 字符")
    fmt = (response_format or "wav").strip().lower()
    if fmt not in {"wav", "mp3", "pcm"}:
        raise QwenVoiceValidationError("response_format 仅支持 wav / mp3 / pcm")
    if sample_rate not in {16000, 24000, 48000}:
        raise QwenVoiceValidationError("sample_rate 仅支持 16000 / 24000 / 48000")

    model = (target_model or QWEN_VOICE_TARGET_MODEL).strip()
    if not model:
        raise QwenVoiceValidationError("缺少 target_model")
    hints = _normalize_language_hints(language_hints) or ["zh"]

    input_payload: dict[str, Any] = {
        "action": "create_voice",
        "target_model": model,
        "voice_prompt": prompt,
        "preview_text": preview,
        "prefix": normalize_prefix(prefix),
        "language_hints": hints,
    }
    data = await _post_action(
        input_payload,
        parameters={"sample_rate": sample_rate, "response_format": fmt},
    )
    output = data.get("output") or {}
    voice_id = (output.get("voice_id") or "").strip()
    if not voice_id:
        raise QwenVoiceError("Qwen 音色服务返回缺少 output.voice_id")

    preview_audio = output.get("preview_audio") or {}
    preview_bytes = b""
    raw_data = (preview_audio.get("data") or "").strip()
    if raw_data:
        if len(raw_data) > ((MAX_PROVIDER_AUDIO_BYTES + 2) // 3) * 4 + 16:
            raise QwenVoiceError("Qwen 音色预览音频超过大小上限")
        try:
            preview_bytes = base64.b64decode(raw_data)
        except ValueError as exc:
            raise QwenVoiceError("Qwen 音色预览音频 Base64 无法解码") from exc
        if len(preview_bytes) > MAX_PROVIDER_AUDIO_BYTES:
            raise QwenVoiceError("Qwen 音色预览音频超过大小上限")
    return {
        "voice_id": voice_id,
        "target_model": output.get("target_model") or model,
        "preview_audio": preview_bytes,
        "preview_format": preview_audio.get("response_format") or fmt,
        "sample_rate": preview_audio.get("sample_rate") or sample_rate,
        "request_id": data.get("request_id") or "",
        "usage": data.get("usage") or {},
    }


async def create_clone_voice(
    *,
    audio_source: str,
    target_model: str | None = None,
    prefix: str | None = None,
    language_hints: list[str] | None = None,
    max_prompt_audio_length: float | None = None,
    enable_preprocess: bool | None = None,
    enable_volume_normalization: bool | None = None,
) -> dict[str, Any]:
    cloned_from = _validate_audio_source(audio_source)
    model = (target_model or QWEN_VOICE_TARGET_MODEL).strip()
    if not model:
        raise QwenVoiceValidationError("缺少 target_model")
    if max_prompt_audio_length is not None and not (
        3.0 <= max_prompt_audio_length <= 30.0
    ):
        raise QwenVoiceValidationError("max_prompt_audio_length 取值范围 3.0-30.0 秒")

    input_payload: dict[str, Any] = {
        "action": "create_voice",
        "target_model": model,
        "prefix": normalize_prefix(prefix),
        "audio": cloned_from,
    }
    hints = _normalize_language_hints(language_hints)
    if hints:
        input_payload["language_hints"] = hints
    if max_prompt_audio_length is not None:
        input_payload["max_prompt_audio_length"] = float(max_prompt_audio_length)
    if enable_preprocess is not None:
        input_payload["enable_preprocess"] = bool(enable_preprocess)
    if enable_volume_normalization is not None:
        input_payload["enable_volume_normalization"] = (
            "true" if enable_volume_normalization else "false"
        )

    data = await _post_action(input_payload)
    output = data.get("output") or {}
    voice_id = (output.get("voice_id") or "").strip()
    if not voice_id:
        raise QwenVoiceError("Qwen 音色服务返回缺少 output.voice_id")
    return {
        "voice_id": voice_id,
        "target_model": model,
        "request_id": data.get("request_id") or "",
        "usage": data.get("usage") or {},
    }


async def list_voices(
    *,
    prefix: str | None = None,
    page_index: int = 0,
    page_size: int = 10,
) -> dict[str, Any]:
    if page_index < 0:
        raise QwenVoiceValidationError("page_index 不能为负数")
    if not (1 <= page_size <= 100):
        raise QwenVoiceValidationError("page_size 取值范围 1-100")
    input_payload: dict[str, Any] = {
        "action": "list_voice",
        "page_index": page_index,
        "page_size": page_size,
    }
    if prefix and prefix.strip():
        input_payload["prefix"] = prefix.strip()
    data = await _post_action(input_payload)
    output = data.get("output") or {}
    return {
        "voices": list(output.get("voice_list") or []),
        "request_id": data.get("request_id") or "",
        "usage": data.get("usage") or {},
    }


async def _query_voice_output(voice_id: str) -> tuple[dict[str, Any], str]:
    value = (voice_id or "").strip()
    if not value:
        raise QwenVoiceValidationError("voice_id 不能为空")
    data = await _post_action({"action": "query_voice", "voice_id": value})
    output = data.get("output") or {}
    return output, data.get("request_id") or ""


async def query_voice(voice_id: str) -> dict[str, Any]:
    output, request_id = await _query_voice_output(voice_id)
    return {
        "voice": output,
        "request_id": request_id,
    }


async def delete_voice(voice_id: str) -> dict[str, Any]:
    value = (voice_id or "").strip()
    if not value:
        raise QwenVoiceValidationError("voice_id 不能为空")
    data = await _post_action({"action": "delete_voice", "voice_id": value})
    return {
        "ok": True,
        "voice_id": value,
        "request_id": data.get("request_id") or "",
    }


async def poll_voice_ready(
    voice_id: str,
    *,
    timeout_sec: float = 30.0,
    interval_sec: float = 1.0,
) -> dict[str, Any]:
    """轮询音色审核状态；超时返回最后一次结果（status 仍为 DEPLOYING）。"""
    deadline = time.monotonic() + max(0.0, timeout_sec)
    delay = max(0.05, interval_sec)
    while True:
        output, request_id = await _query_voice_output(voice_id)
        status = str(output.get("status") or "").upper()
        if status == "OK":
            return {"voice": output, "status": "OK", "request_id": request_id}
        if status == "UNDEPLOYED":
            raise QwenVoiceError(
                f"音色审核未通过（status=UNDEPLOYED, voice_id={voice_id}）"
            )
        if time.monotonic() >= deadline:
            return {
                "voice": output,
                "status": status or "DEPLOYING",
                "request_id": request_id,
            }
        await asyncio.sleep(delay)
