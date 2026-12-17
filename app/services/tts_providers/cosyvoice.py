"""CosyVoice HTTP sidecar（官方 FastAPI /inference_instruct2）。

VIP 不内嵌 torch/权重：GPU 跑在独立进程；本模块只做 HTTP 客户端。
协议对齐 FunAudioLLM/CosyVoice runtime/python/fastapi/server.py。
"""

from __future__ import annotations

import logging
import struct
import wave
from pathlib import Path

import httpx

from app.config import (
    BASE_DIR,
    COSYVOICE_ENDPOINT,
    COSYVOICE_INSTRUCT,
    COSYVOICE_REF_WAV,
    COSYVOICE_SAMPLE_RATE,
    COSYVOICE_TIMEOUT_SEC,
    COSYVOICE_URL,
)
from app.services.tts_providers.base import SynthesizeRequest

logger = logging.getLogger(__name__)


class CosyVoiceProvider:
    name = "cosyvoice"

    def available(self) -> bool:
        if not (COSYVOICE_URL or "").strip():
            return False
        ref = self.resolve_ref(None)
        return ref is not None and ref.is_file()

    def resolve_ref(self, override: Path | None) -> Path | None:
        if override is not None:
            return override if override.is_file() else None
        raw = (COSYVOICE_REF_WAV or "").strip()
        if not raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            path = BASE_DIR / path
        return path if path.is_file() else None

    def resolve_instruct(self, override: str) -> str:
        text = (override or COSYVOICE_INSTRUCT or "").strip()
        if text and "<|endofprompt|>" not in text:
            # CosyVoice3 instruct 习惯带结束符；缺则补上
            text = text.rstrip("。") + "。<|endofprompt|>"
        return text

    async def synthesize(self, req: SynthesizeRequest) -> Path:
        base = (COSYVOICE_URL or "").rstrip("/")
        if not base:
            raise RuntimeError(
                "TTS_PROVIDER=cosyvoice 但未配置 COSYVOICE_URL（自托管 FastAPI 地址）"
            )
        ref = self.resolve_ref(req.voice_ref)
        if ref is None:
            raise RuntimeError(
                "CosyVoice 需要自有参考干声：配置 COSYVOICE_REF_WAV 或 IP YAML voice_ref"
                "（禁止克隆真人/明星；须授权或自制合成音色资产）"
            )
        instruct = self.resolve_instruct(req.instruct)
        if not instruct:
            raise RuntimeError("CosyVoice instruct 为空：配置 COSYVOICE_INSTRUCT 或 IP/预设")

        url = f"{base}{COSYVOICE_ENDPOINT}"
        timeout = httpx.Timeout(COSYVOICE_TIMEOUT_SEC)
        async with httpx.AsyncClient(timeout=timeout) as client:
            with ref.open("rb") as fh:
                files = {"prompt_wav": (ref.name, fh, "audio/wav")}
                data = {
                    "tts_text": req.text,
                    "instruct_text": instruct,
                }
                try:
                    resp = await client.post(url, data=data, files=files)
                except httpx.HTTPError as exc:
                    raise RuntimeError(f"CosyVoice 不可达 ({url}): {exc}") from exc

        if resp.status_code >= 400:
            detail = (resp.text or "")[:300]
            raise RuntimeError(
                f"CosyVoice HTTP {resp.status_code} ({url}): {detail or 'error'}"
            )

        pcm = resp.content
        if not pcm:
            raise RuntimeError("CosyVoice 返回空音频")

        wav_path = req.out_path.with_suffix(".wav")
        _pcm_s16le_to_wav(pcm, wav_path, sample_rate=COSYVOICE_SAMPLE_RATE)
        logger.info(
            "cosyvoice saved %s bytes=%s ref=%s",
            wav_path,
            len(pcm),
            ref.name,
        )
        return wav_path


def _pcm_s16le_to_wav(pcm: bytes, out_path: Path, *, sample_rate: int) -> None:
    """官方 sidecar 流式返回 raw int16 PCM（无 WAV 头）。"""
    if len(pcm) < 2:
        raise RuntimeError("CosyVoice PCM 过短")
    # 若误返回了已带头的 WAV，直接落盘
    if pcm[:4] == b"RIFF":
        out_path.write_bytes(pcm)
        return
    n_frames = len(pcm) // 2
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        # 奇数尾字节丢弃
        wf.writeframes(pcm[: n_frames * 2])


def probe_reachable(timeout_sec: float = 2.0) -> bool:
    """健康检查轻探活（不合成）。"""
    base = (COSYVOICE_URL or "").strip().rstrip("/")
    if not base:
        return False
    try:
        with httpx.Client(timeout=timeout_sec) as client:
            # 官方 server 无统一 /health；根路径或任意探活
            for path in ("/docs", "/", COSYVOICE_ENDPOINT):
                try:
                    r = client.get(f"{base}{path}")
                    if r.status_code < 500:
                        return True
                except httpx.HTTPError:
                    continue
    except Exception:  # noqa: BLE001
        return False
    return False
