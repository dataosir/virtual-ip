"""阿里云百炼 Qwen-TTS（qwen3-tts-flash）HTTP provider。

协议：POST {base}/services/aigc/multimodal-generation/generation
鉴权：Authorization: Bearer $DASHSCOPE_API_KEY
返回：output.audio.url（24h OSS 链接）或 output.audio.data（Base64）
单个请求文本上限 600 字符；超长在 provider 内切块后拼接。
"""

from __future__ import annotations

import asyncio
import base64
import logging
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.config import (
    FFMPEG_TIMEOUT_SECONDS,
    MAX_PROVIDER_AUDIO_BYTES,
    QWEN_TTS_API_KEY,
    QWEN_TTS_BASE_URL,
    QWEN_TTS_LANGUAGE,
    QWEN_TTS_MODEL,
    QWEN_TTS_TIMEOUT_SEC,
    QWEN_TTS_VOICE,
)
from app.services.qwen_voices import infer_target_model
from app.services.tts_providers.base import SynthesizeRequest

logger = logging.getLogger(__name__)

_GENERATION_PATH = "/services/aigc/multimodal-generation/generation"
_SPEECH_SYNTHESIZER_PATH = "/services/audio/tts/SpeechSynthesizer"
# 官方文档标注单请求最大 600 字符；留一点余量
MAX_CHARS_PER_REQUEST = 580
_RETRY_STATUSES = {429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3
_BREAK_CHARS = "。！？!?；;\n，,"
_EDGE_VOICE_RE = re.compile(r"^(zh|en|ja|ko|yue|wuu)-[A-Z]{2}-")
_SUFFIXES = {".wav", ".mp3", ".ogg", ".flac", ".opus"}


class QwenTtsProvider:
    name = "qwen"

    def available(self) -> bool:
        return bool((QWEN_TTS_API_KEY or "").strip())

    def resolve_voice(self, requested: str) -> str:
        """IP/全局 voice_id 若仍是 edge 音色名，回退到 QWEN_TTS_VOICE。"""
        voice = (requested or "").strip()
        if voice and not _EDGE_VOICE_RE.match(voice) and not voice.endswith("-Neural"):
            return voice
        return (QWEN_TTS_VOICE or "Cherry").strip()

    async def synthesize(self, req: SynthesizeRequest) -> Path:
        api_key = (QWEN_TTS_API_KEY or "").strip()
        if not api_key:
            raise RuntimeError(
                "TTS_PROVIDER=qwen 但未配置 QWEN_TTS_API_KEY / DASHSCOPE_API_KEY"
            )
        text = (req.text or "").strip()
        if not text:
            raise RuntimeError("Qwen-TTS 文本为空，无法合成")

        voice = self.resolve_voice(req.voice)
        chunks = _split_text(text, MAX_CHARS_PER_REQUEST)
        timeout = httpx.Timeout(QWEN_TTS_TIMEOUT_SEC)
        model = (
            infer_target_model(voice) or (QWEN_TTS_MODEL or "qwen3-tts-flash").strip()
        )
        use_speech_synthesizer = bool(infer_target_model(voice)) or model.startswith(
            ("qwen-audio-", "cosyvoice-")
        )
        path = _SPEECH_SYNTHESIZER_PATH if use_speech_synthesizer else _GENERATION_PATH
        url = f"{QWEN_TTS_BASE_URL.rstrip('/')}{path}"

        async with httpx.AsyncClient(timeout=timeout) as client:
            results = []
            for idx, chunk in enumerate(chunks):
                audio_bytes, suffix = await self._request_audio(
                    client,
                    api_key=api_key,
                    url=url,
                    text=chunk,
                    voice=voice,
                    model=model,
                    speech_synthesizer=use_speech_synthesizer,
                )
                logger.info(
                    "qwen tts chunk %s/%s chars=%s bytes=%s",
                    idx + 1,
                    len(chunks),
                    len(chunk),
                    len(audio_bytes),
                )
                results.append((audio_bytes, suffix))

        return _write_output(req.out_path, results)

    async def _request_audio(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str,
        url: str,
        text: str,
        voice: str,
        model: str,
        speech_synthesizer: bool,
    ) -> tuple[bytes, str]:
        if speech_synthesizer:
            payload: dict = {
                "model": model,
                "input": {
                    "text": text,
                    "voice": voice,
                    "format": "wav",
                    "sample_rate": 24000,
                },
            }
        else:
            payload = {
                "model": model,
                "input": {
                    "text": text,
                    "voice": voice,
                },
            }
            language = (QWEN_TTS_LANGUAGE or "").strip()
            if language:
                payload["input"]["language_type"] = language

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        resp = await self._post_with_retry(client, url, payload=payload, headers=headers)
        try:
            data = resp.json()
        except ValueError as exc:
            raise RuntimeError(
                f"Qwen-TTS 返回非 JSON (HTTP {resp.status_code}): "
                f"{(resp.text or '')[:200]}"
            ) from exc

        if resp.status_code >= 400 or data.get("code") or data.get("status_code") not in (
            200,
            None,
        ):
            code = data.get("code") or data.get("status_code") or resp.status_code
            message = data.get("message") or (resp.text or "")[:200]
            request_id = data.get("request_id") or ""
            raise RuntimeError(
                f"Qwen-TTS 调用失败 code={code} request_id={request_id}: {message}"
            )

        audio = (data.get("output") or {}).get("audio") or {}
        audio_url = (audio.get("url") or "").strip()
        audio_data = (audio.get("data") or "").strip()
        if audio_data:
            if len(audio_data) > ((MAX_PROVIDER_AUDIO_BYTES + 2) // 3) * 4 + 16:
                raise RuntimeError("Qwen-TTS 返回的音频 Base64 超过大小上限")
            try:
                decoded = base64.b64decode(audio_data)
            except ValueError as exc:
                raise RuntimeError("Qwen-TTS 返回的音频 Base64 无法解码") from exc
            if len(decoded) > MAX_PROVIDER_AUDIO_BYTES:
                raise RuntimeError("Qwen-TTS 返回的音频超过大小上限")
            return decoded, _guess_suffix(audio_url, "")
        if audio_url:
            return await self._download(client, audio_url)
        raise RuntimeError("Qwen-TTS 返回缺少 output.audio.url 与 output.audio.data")

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        payload: dict,
        headers: dict,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code in _RETRY_STATUSES and attempt < _MAX_ATTEMPTS:
                    await asyncio.sleep(attempt)
                    continue
                return resp
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt >= _MAX_ATTEMPTS:
                    break
                await asyncio.sleep(attempt)
        raise RuntimeError(f"Qwen-TTS 请求失败 ({url}): {last_exc}")

    async def _download(
        self, client: httpx.AsyncClient, audio_url: str
    ) -> tuple[bytes, str]:
        if urlparse(audio_url).scheme.lower() != "https":
            raise RuntimeError("Qwen-TTS 音频链接必须为 https")
        # OSS 预签名链接：不能带 Authorization 头
        last_exc: Exception | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                if hasattr(client, "stream"):
                    async with client.stream("GET", audio_url) as resp:
                        if resp.status_code >= 400:
                            raise RuntimeError(
                                f"Qwen-TTS 音频下载失败 HTTP {resp.status_code}"
                            )
                        declared = resp.headers.get("content-length")
                        if declared and int(declared) > MAX_PROVIDER_AUDIO_BYTES:
                            raise RuntimeError("Qwen-TTS 音频超过大小上限")
                        parts: list[bytes] = []
                        total = 0
                        async for chunk in resp.aiter_bytes():
                            total += len(chunk)
                            if total > MAX_PROVIDER_AUDIO_BYTES:
                                raise RuntimeError("Qwen-TTS 音频超过大小上限")
                            parts.append(chunk)
                        content = b"".join(parts)
                        content_type = (
                            resp.headers.get("content-type") or ""
                        ).lower()
                else:
                    resp = await client.get(audio_url)
                    if resp.status_code >= 400:
                        raise RuntimeError(
                            f"Qwen-TTS 音频下载失败 HTTP {resp.status_code}"
                        )
                    content = resp.content
                    if len(content) > MAX_PROVIDER_AUDIO_BYTES:
                        raise RuntimeError("Qwen-TTS 音频超过大小上限")
                    content_type = (
                        resp.headers.get("content-type") or ""
                    ).lower()
                break
            except RuntimeError:
                raise
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt >= _MAX_ATTEMPTS:
                    raise RuntimeError(f"Qwen-TTS 音频下载失败: {exc}") from exc
                await asyncio.sleep(attempt)
        else:
            raise RuntimeError(f"Qwen-TTS 音频下载失败: {last_exc}")
        if not content:
            raise RuntimeError("Qwen-TTS 下载到空音频")
        suffix = _guess_suffix(audio_url, content_type)
        return content, suffix


def _split_text(text: str, limit: int) -> list[str]:
    """按句读/逗号优先切块，保证每块不超过 limit 字符。"""
    rest = text.strip()
    chunks: list[str] = []
    while len(rest) > limit:
        window = rest[:limit]
        cut = max(window.rfind(ch) for ch in _BREAK_CHARS) + 1
        if cut <= 0 or cut < limit // 2:
            cut = limit
        piece = rest[:cut].strip()
        if piece:
            chunks.append(piece)
        rest = rest[cut:].strip()
    if rest:
        chunks.append(rest)
    return chunks


def _guess_suffix(url: str, content_type: str) -> str:
    path_suffix = Path(urlparse(url).path).suffix.lower() if url else ""
    if path_suffix in _SUFFIXES:
        return path_suffix
    ct = (content_type or "").lower()
    if "mpeg" in ct or "mp3" in ct:
        return ".mp3"
    if "ogg" in ct:
        return ".ogg"
    if "flac" in ct:
        return ".flac"
    return ".wav"


def _write_output(out_path: Path, results: list[tuple[bytes, str]]) -> Path:
    if not results:
        raise RuntimeError("Qwen-TTS 无音频输出")
    suffix = results[0][1]
    final = (
        out_path
        if out_path.suffix.lower() == suffix
        else out_path.with_suffix(suffix)
    )
    final.parent.mkdir(parents=True, exist_ok=True)
    if len(results) == 1:
        final.write_bytes(results[0][0])
        return final

    if suffix == ".wav":
        _write_concat_wav(final, [bytes_ for bytes_, _ in results])
        return final

    with tempfile.TemporaryDirectory(prefix="vip-qwen-") as tmp:
        tmp_dir = Path(tmp)
        parts = []
        for idx, (data, part_suffix) in enumerate(results):
            part = tmp_dir / f"part-{idx:03d}{part_suffix}"
            part.write_bytes(data)
            parts.append(part)
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError(
                "Qwen-TTS 多段音频合并需要 ffmpeg（或返回 wav 格式）"
            )
        list_file = tmp_dir / "concat.txt"
        list_file.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in parts) + "\n",
            encoding="utf-8",
        )
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            str(final),
        ]
        subprocess.run(
            cmd, check=True, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS
        )
    return final


def _write_concat_wav(final: Path, chunks: list[bytes]) -> None:
    import io

    with wave.open(io.BytesIO(chunks[0]), "rb") as first:
        params = first.getparams()
    with wave.open(str(final), "wb") as out:
        out.setnchannels(params.nchannels)
        out.setsampwidth(params.sampwidth)
        out.setframerate(params.framerate)
        for idx, data in enumerate(chunks):
            with wave.open(io.BytesIO(data), "rb") as src:
                p = src.getparams()
                if (
                    p.nchannels != params.nchannels
                    or p.sampwidth != params.sampwidth
                    or p.framerate != params.framerate
                ):
                    raise RuntimeError(
                        f"Qwen-TTS 第 {idx + 1} 段 WAV 参数不一致，无法拼接"
                    )
                out.writeframes(src.readframes(src.getnframes()))
