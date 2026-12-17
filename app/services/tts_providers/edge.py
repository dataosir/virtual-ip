from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from app.config import TTS_VOICE_CHOICES
from app.services.expressiveness import segment_rate_pitch
from app.services.tts_providers.base import SynthesizeRequest

logger = logging.getLogger(__name__)

# 同文案换音色时优先序（Yunxi 偶发空包时换晓晓等）
_FALLBACK_VOICES: tuple[str, ...] = tuple(
    v for v in TTS_VOICE_CHOICES if v
) or ("zh-CN-XiaoxiaoNeural",)


def normalize_edge_text(text: str) -> str:
    """去掉易导致 edge 空包的符号，保留语义。"""
    t = (text or "").strip()
    if not t:
        return t
    # 零宽 / BOM
    t = re.sub(r"[\u200b-\u200f\ufeff]", "", t)
    # 书名号/直角引号 → 普通引号或去掉
    t = t.replace("「", "“").replace("」", "”")
    t = t.replace("『", "“").replace("』", "”")
    # 破折号、省略号 → 中文逗号/句号（部分 voice 对 —— 空包）
    t = t.replace("——", "，").replace("–", "，").replace("—", "，")
    t = t.replace("…", "。").replace("...", "。")
    # 孤立 Markdown 分隔线（防御；主路径应已在 sanitize_for_speech 去掉）
    if re.fullmatch(r"[-*_|=.\s]+", t):
        return ""
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


class EdgeProvider:
    name = "edge"

    def available(self) -> bool:
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            return False
        return True

    async def synthesize(self, req: SynthesizeRequest) -> Path:
        try:
            import edge_tts
            from edge_tts.exceptions import IncompleteAudio, NoAudioReceived
        except ImportError as exc:
            raise RuntimeError("未安装 edge-tts，请 make install") from exc

        out_path = req.out_path
        if out_path.suffix.lower() != ".mp3":
            out_path = out_path.with_suffix(".mp3")

        text = normalize_edge_text(req.text)
        if not text:
            raise RuntimeError("edge-tts 文本为空，无法合成")

        rate, pitch = segment_rate_pitch(
            text,
            base_rate=req.rate,
            base_pitch=req.pitch,
            index=req.index,
            jitter=req.jitter,
        )

        primary = (req.voice or "").strip() or "zh-CN-XiaoxiaoNeural"
        voices: list[str] = [primary]
        for v in _FALLBACK_VOICES:
            if v not in voices:
                voices.append(v)

        # 尝试：原音色+起伏 → 原音色中性 → 备用音色中性
        plans: list[tuple[str, str, str]] = [(voices[0], rate, pitch)]
        if (rate, pitch) != ("+0%", "+0Hz"):
            plans.append((voices[0], "+0%", "+0Hz"))
        for v in voices[1:]:
            plans.append((v, "+0%", "+0Hz"))

        last_err: Exception | None = None
        for voice, r, p in plans:
            for attempt in range(1, 4):
                try:
                    communicate = edge_tts.Communicate(
                        text,
                        voice=voice,
                        rate=r,
                        pitch=p,
                        max_retries=3,
                        retry_delay=1.5,
                    )
                    await communicate.save(str(out_path))
                    if voice != primary or (r, p) != (rate, pitch):
                        logger.warning(
                            "edge-tts 回退成功 voice=%s rate=%s pitch=%s (原 %s %s %s)",
                            voice,
                            r,
                            p,
                            primary,
                            rate,
                            pitch,
                        )
                    else:
                        logger.info(
                            "edge-tts saved %s voice=%s rate=%s pitch=%s",
                            out_path,
                            voice,
                            r,
                            p,
                        )
                    return out_path
                except IncompleteAudio as exc:
                    last_err = exc
                    logger.warning(
                        "edge IncompleteAudio voice=%s attempt=%s: %s",
                        voice,
                        attempt,
                        exc,
                    )
                    await asyncio.sleep(2 ** (attempt - 1))
                except NoAudioReceived as exc:
                    last_err = exc
                    msg = str(exc)
                    # 「正常结束但无音频」换参/换音色；连接中断则退避重试
                    if "finished the request without sending any audio" in msg:
                        logger.warning(
                            "edge 空包(文本/音色) voice=%s text=%r: %s",
                            voice,
                            text[:60],
                            exc,
                        )
                        break
                    logger.warning(
                        "edge NoAudioReceived voice=%s attempt=%s: %s",
                        voice,
                        attempt,
                        exc,
                    )
                    await asyncio.sleep(2 ** (attempt - 1))

        preview = text[:80].replace("\n", " ")
        raise RuntimeError(
            "edge-tts 未返回音频（文本可能含该音色发不出的字，或服务繁忙）。"
            f" 试听片段: 「{preview}」。可换 voice_id / 稍后重试。"
            " 说明: https://github.com/rany2/edge-tts/blob/master/TROUBLESHOOTING.md"
        ) from last_err
