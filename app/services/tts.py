"""TTS 编排：切段停顿 + 气口 + 可插拔 provider（edge / cosyvoice / mock）。"""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import (
    FFMPEG_TIMEOUT_SECONDS,
    TTS_ADAPTIVE_CONCURRENCY,
    TTS_BREATH_ASSET,
    TTS_BREATH_ENABLED,
    TTS_BREATH_EVERY_N,
    TTS_BREATH_MIN_PAUSE_MS,
    TTS_BREATH_VOLUME,
    TTS_PITCH,
    TTS_PROVIDER,
    TTS_RATE,
    TTS_SEGMENT_CHUNK_CHARS,
    TTS_SEGMENT_PAUSE_SPLIT_MS,
    TTS_VOICE,
)
from app.services import tts_cache
from app.services.breath import default_breath_path, ensure_breath_asset
from app.services.prosody import ProsodySegment, is_speakable, parse_prosody_segments
from app.services.tts_concurrency import (
    AdaptiveConcurrency,
    concurrency_bounds,
    recommended_limit,
    remember_limit,
)
from app.services.tts_providers import (
    SynthesizeRequest,
    resolve_provider_chain,
)
from app.services.tts_providers.base import TtsProvider

logger = logging.getLogger(__name__)


def _merge_segments_for_slow_tts(
    segments: list[ProsodySegment],
    *,
    max_chars: int = 360,
) -> list[ProsodySegment]:
    """把短句合并成更大块，减少慢引擎往返次数。"""
    if not segments:
        return []
    out: list[ProsodySegment] = []
    buf: list[str] = []
    buf_len = 0
    last_pause = 0
    for seg in segments:
        piece = seg.text.strip()
        if not piece:
            last_pause = max(last_pause, seg.pause_after_ms)
            continue
        if buf and buf_len + len(piece) > max_chars:
            out.append(
                ProsodySegment(text="".join(buf), pause_after_ms=last_pause)
            )
            buf = []
            buf_len = 0
        buf.append(piece)
        buf_len += len(piece)
        last_pause = seg.pause_after_ms
    if buf:
        out.append(ProsodySegment(text="".join(buf), pause_after_ms=last_pause))
    return out or segments


def _coalesce_segments_for_fast_tts(
    segments: list[ProsodySegment],
    *,
    max_chars: int = 560,
    pause_split_ms: int = 550,
) -> list[ProsodySegment]:
    """把句间短停顿的相邻短句合并成大块，保留段落/显式长停顿。

    句内标点交给 TTS 引擎产生自然停顿；只有 >= pause_split_ms 的停顿
    才切块并插入静音，从而把每章几十~几百次请求压到十几次。
    """
    if not segments:
        return []
    out: list[ProsodySegment] = []
    buf: list[str] = []
    buf_len = 0
    pending_pause = 0
    for seg in segments:
        piece = seg.text.strip()
        if not piece:
            pending_pause = max(pending_pause, seg.pause_after_ms)
            continue
        must_split = (
            pause_split_ms > 0 and pending_pause >= pause_split_ms
        )
        if buf and (must_split or buf_len + len(piece) > max_chars):
            out.append(
                ProsodySegment(text="".join(buf), pause_after_ms=pending_pause)
            )
            buf = []
            buf_len = 0
            pending_pause = 0
        buf.append(piece)
        buf_len += len(piece)
        pending_pause = seg.pause_after_ms
    if buf:
        out.append(ProsodySegment(text="".join(buf), pause_after_ms=pending_pause))
    return out or segments


async def synthesize_to_file(
    text: str,
    out_path: Path,
    *,
    voice: str | None = None,
    provider: str | None = None,
    rate: str | None = None,
    pitch: str | None = None,
    jitter: bool = True,
    instruct: str | None = None,
    voice_ref: Path | None = None,
) -> Path:
    voice = voice or TTS_VOICE
    rate = rate or TTS_RATE
    pitch = pitch or TTS_PITCH
    instruct = (instruct or "").strip()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    chain = resolve_provider_chain(provider or TTS_PROVIDER)
    last_err: Exception | None = None
    for eng in chain:
        try:
            return await _synthesize_with_provider(
                eng,
                text,
                out_path,
                voice=voice,
                rate=rate,
                pitch=pitch,
                jitter=jitter,
                instruct=instruct,
                voice_ref=voice_ref,
            )
        except Exception as exc:  # noqa: BLE001 — 尝试降级
            last_err = exc
            if eng is chain[-1]:
                break
            logger.warning(
                "TTS provider %s 失败，降级 → %s: %s",
                eng.name,
                chain[chain.index(eng) + 1].name,
                exc,
            )
    assert last_err is not None
    raise last_err


async def _synthesize_with_provider(
    eng: TtsProvider,
    text: str,
    out_path: Path,
    *,
    voice: str,
    rate: str,
    pitch: str,
    jitter: bool,
    instruct: str,
    voice_ref: Path | None,
) -> Path:
    segments = parse_prosody_segments(text)
    if not segments:
        fallback = text.strip()
        if is_speakable(fallback):
            segments = [ProsodySegment(text=fallback, pause_after_ms=0)]
    segments = [s for s in segments if is_speakable(s.text)]
    if not segments:
        raise RuntimeError("口播文本无可朗读内容（可能全是 Markdown 分隔线等符号）")

    # CosyVoice/本机 GPU：每段一次推理极慢 → 合并成少段（标点停顿留给模型）
    if eng.name == "cosyvoice" and len(segments) > 1:
        before = len(segments)
        segments = _merge_segments_for_slow_tts(segments, max_chars=360)
        logger.info(
            "cosyvoice coalesce segments %s → %s",
            before,
            len(segments),
        )
    # edge/qwen：按句拆段会产生大量串行网络请求 → 合并短句、保留段落长停顿
    if eng.name in {"edge", "qwen"} and len(segments) > 1:
        before = len(segments)
        segments = _coalesce_segments_for_fast_tts(
            segments,
            max_chars=TTS_SEGMENT_CHUNK_CHARS,
            pause_split_ms=TTS_SEGMENT_PAUSE_SPLIT_MS,
        )
        logger.info(
            "%s coalesce segments %s → %s",
            eng.name,
            before,
            len(segments),
        )

    def _cache_key(idx: int, seg_text: str) -> str:
        if not tts_cache.enabled():
            return ""
        effective_voice = voice
        if eng.name == "qwen" and hasattr(eng, "resolve_voice"):
            try:
                effective_voice = eng.resolve_voice(voice)
            except Exception:  # noqa: BLE001 — 仅用于缓存键，失败沿用原值
                effective_voice = voice
        return tts_cache.build_cache_key(
            provider=eng.name,
            text=seg_text,
            voice=effective_voice,
            rate=rate,
            pitch=pitch,
            instruct=instruct,
            voice_ref=voice_ref,
            index=idx,
            jitter=jitter,
            options=tts_cache.provider_cache_options(eng.name),
        )

    async def _one(idx: int, seg_text: str, dest: Path) -> Path:
        return await eng.synthesize(
            SynthesizeRequest(
                text=seg_text,
                out_path=dest,
                voice=voice,
                rate=rate,
                pitch=pitch,
                instruct=instruct,
                voice_ref=voice_ref,
                index=idx,
                jitter=jitter,
            )
        )

    # 无额外静音且仅一段：同样走缓存，避免重试/微调重复请求
    if len(segments) == 1 and segments[0].pause_after_ms <= 0:
        seg_text = segments[0].text
        key = _cache_key(0, seg_text)
        use_cache = bool(key) and out_path.suffix.lower() == ".mp3"
        if use_cache and await asyncio.to_thread(tts_cache.restore, key, out_path):
            logger.info(
                "tts cache hit %s provider=%s single",
                out_path,
                eng.name,
            )
            return out_path
        written = await _one(0, seg_text, out_path)
        if key and Path(written).suffix.lower() == ".mp3" and Path(written).is_file():
            await asyncio.to_thread(tts_cache.store, key, Path(written))
        return written

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning(
            "未找到 ffmpeg，无法插入精确静音停顿；退化为单段合成。"
            "安装 ffmpeg 后可启用切段停顿。"
        )
        flat = " …… ".join(s.text for s in segments)
        return await _one(0, flat, out_path)

    breath_path: Path | None = None
    if TTS_BREATH_ENABLED:
        asset = Path(TTS_BREATH_ASSET) if TTS_BREATH_ASSET else default_breath_path()
        try:
            breath_path = ensure_breath_asset(asset)
        except OSError as exc:
            logger.warning("气口素材不可用，退回纯静音: %s", exc)
            breath_path = None

    with tempfile.TemporaryDirectory(prefix="vip-tts-") as tmp:
        tmp_dir = Path(tmp)
        initial_limit, minimum_limit, maximum_limit = concurrency_bounds()
        limiter = AdaptiveConcurrency(
            initial=recommended_limit(eng.name),
            minimum=minimum_limit,
            maximum=maximum_limit,
            adaptive=bool(TTS_ADAPTIVE_CONCURRENCY),
            on_change=lambda value, name=eng.name: remember_limit(name, value),
        )
        cache_hits = 0
        cache_stores = 0

        async def _render_audio(idx: int, seg_text: str) -> tuple[int, Path]:
            nonlocal cache_hits, cache_stores
            part = tmp_dir / f"part-{idx:03d}.mp3"
            key = _cache_key(idx, seg_text)
            if key and await asyncio.to_thread(tts_cache.restore, key, part):
                cache_hits += 1
                return idx, part
            async with limiter.slot():
                # 进入并发槽后复核一次，避免同段重复请求
                if key and await asyncio.to_thread(tts_cache.restore, key, part):
                    cache_hits += 1
                    return idx, part
                written = await _one(idx, seg_text, part)
                # provider 可能写出 .wav；统一成可 concat 的 mp3
                final_part = await asyncio.to_thread(
                    _ensure_mp3, ffmpeg, written, part
                )
                if key and await asyncio.to_thread(
                    tts_cache.store, key, final_part
                ):
                    cache_stores += 1
                return idx, final_part

        pause_plan: dict[int, tuple[Path, int, bool]] = {}
        long_pause_idx = 0
        for idx, seg in enumerate(segments):
            if seg.pause_after_ms > 0 and idx < len(segments) - 1:
                pad = tmp_dir / f"silence-{idx:03d}.mp3"
                use_breath = (
                    breath_path is not None
                    and seg.pause_after_ms >= TTS_BREATH_MIN_PAUSE_MS
                )
                if use_breath:
                    long_pause_idx += 1
                    use_breath = long_pause_idx % TTS_BREATH_EVERY_N == 0
                pause_plan[idx] = (pad, seg.pause_after_ms, use_breath)

        async def _render_pause(
            pad: Path, duration_ms: int, use_breath: bool
        ) -> Path:
            def _run() -> None:
                if use_breath and breath_path is not None:
                    _ffmpeg_pause_with_breath(
                        ffmpeg,
                        pad,
                        duration_ms,
                        breath_path,
                        volume=TTS_BREATH_VOLUME,
                    )
                else:
                    _ffmpeg_silence(ffmpeg, pad, duration_ms)

            await asyncio.to_thread(_run)
            return pad

        audio_tasks = [
            asyncio.create_task(_render_audio(idx, seg.text))
            for idx, seg in enumerate(segments)
        ]
        pause_tasks = [
            asyncio.create_task(_render_pause(pad, duration_ms, use_breath))
            for pad, duration_ms, use_breath in pause_plan.values()
        ]
        all_tasks = [*audio_tasks, *pause_tasks]
        try:
            await asyncio.gather(*audio_tasks)
            await asyncio.gather(*pause_tasks)
        except BaseException:
            for task in all_tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*all_tasks, return_exceptions=True)
            raise

        parts = {idx: path for idx, path in (t.result() for t in audio_tasks)}
        pieces: list[Path] = []
        for idx in range(len(segments)):
            pieces.append(parts[idx])
            if idx in pause_plan:
                pieces.append(pause_plan[idx][0])

        final = out_path if out_path.suffix.lower() == ".mp3" else out_path.with_suffix(".mp3")
        _ffmpeg_concat(ffmpeg, pieces, final)
        logger.info(
            "tts saved %s provider=%s segments=%s concurrency=%s/%s cache_hit=%s cache_store=%s",
            final,
            eng.name,
            len(segments),
            limiter.limit,
            initial_limit,
            cache_hits,
            cache_stores,
        )
        return final


def _ensure_mp3(ffmpeg: str, src: Path, dest_mp3: Path) -> Path:
    if src.suffix.lower() == ".mp3":
        return src
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src),
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(dest_mp3),
    ]
    subprocess.run(
        cmd, check=True, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS
    )
    return dest_mp3


def _ffmpeg_silence(ffmpeg: str, out_path: Path, duration_ms: int) -> None:
    sec = max(0.05, duration_ms / 1000.0)
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r=24000:cl=mono:d={sec:.3f}",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(out_path),
    ]
    subprocess.run(
        cmd, check=True, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS
    )


def _ffmpeg_pause_with_breath(
    ffmpeg: str,
    out_path: Path,
    duration_ms: int,
    breath_wav: Path,
    *,
    volume: float = 0.18,
) -> None:
    sec = max(0.05, duration_ms / 1000.0)
    vol = max(0.03, min(0.35, volume))
    delay_ms = max(0, int((duration_ms - 360) / 2))
    filter_complex = (
        f"[1:a]volume={vol:.3f},adelay={delay_ms}|{delay_ms},"
        f"apad=whole_dur={sec:.3f}[b];"
        f"[0:a][b]amix=inputs=2:duration=first:dropout_transition=0"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r=24000:cl=mono:d={sec:.3f}",
        "-i",
        str(breath_wav),
        "-filter_complex",
        filter_complex,
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(out_path),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=30)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        err = getattr(exc, "stderr", b"") or b""
        if isinstance(err, bytes):
            err = err[:200]
        logger.warning("气口混音失败，退回静音: %s", err or exc)
        _ffmpeg_silence(ffmpeg, out_path, duration_ms)


def _ffmpeg_concat(ffmpeg: str, pieces: list[Path], out_path: Path) -> None:
    list_file = pieces[0].parent / "concat.txt"
    lines = [f"file '{p.resolve()}'" for p in pieces]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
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
        str(out_path),
    ]
    try:
        subprocess.run(
            cmd, check=True, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS
        )
    except subprocess.CalledProcessError:
        cmd_re = [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c:a",
            "libmp3lame",
            "-q:a",
            "4",
            str(out_path),
        ]
        subprocess.run(
            cmd_re, check=True, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS
        )


def synthesize_sync(
    text: str,
    out_path: Path,
    *,
    voice: str | None = None,
    provider: str | None = None,
    rate: str | None = None,
    pitch: str | None = None,
    jitter: bool = True,
    instruct: str | None = None,
    voice_ref: Path | None = None,
) -> Path:
    return asyncio.run(
        synthesize_to_file(
            text,
            out_path,
            voice=voice,
            provider=provider,
            rate=rate,
            pitch=pitch,
            jitter=jitter,
            instruct=instruct,
            voice_ref=voice_ref,
        )
    )
