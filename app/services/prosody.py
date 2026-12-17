"""口播韵律：停顿标记与切段。

edge-tts 不支持自定义 SSML ``<break>``，因此用显式标记切段，在 TTS 侧插入静音。
喘气 / 气口采样混音见 docs/tech/PROSODY.md TODO。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 作者可在文稿中手写：{{pause:800}} 毫秒
_EXPLICIT_PAUSE = re.compile(r"\{\{\s*pause\s*:\s*(\d+)\s*\}\}", re.IGNORECASE)
# 内部规范标记（enrich 产出）
_INTERNAL_PAUSE = re.compile(r"\[pause:(\d+)\]")

_SENTENCE_END = re.compile(r"([。！？!?]+)")
_ELLIPSIS = re.compile(r"……+")

# Markdown → 口播：去掉 edge/CosyVoice 发不出的纯符号段（如 --- HR）
_MD_HR = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", re.MULTILINE)
_MD_TABLE_SEP = re.compile(
    r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$",
    re.MULTILINE,
)
_MD_CODE_FENCE = re.compile(r"```[\s\S]*?```")
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_HEADING = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_MD_CHECKBOX = re.compile(r"^(\s*[-*+]\s+)\[[ xX]\]\s+", re.MULTILINE)
_MD_BOLD = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__")
_MD_ITALIC = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)|(?<!_)_([^_]+)_(?!_)")
_MD_INLINE_CODE = re.compile(r"`([^`]+)`")
_SPEAKABLE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbfA-Za-z0-9]")


@dataclass(frozen=True)
class ProsodySegment:
    text: str
    pause_after_ms: int = 0


def is_speakable(text: str) -> bool:
    """是否含可读字符（汉字/字母/数字）；纯 ---、||| 等不可送 TTS。"""
    return bool(_SPEAKABLE.search(text or ""))


def sanitize_for_speech(text: str) -> str:
    """去掉 Markdown 排版噪声，保留可朗读正文。"""
    t = text or ""
    t = _MD_CODE_FENCE.sub(" ", t)
    t = _MD_HR.sub("", t)
    t = _MD_TABLE_SEP.sub("", t)
    t = _MD_IMAGE.sub(lambda m: m.group(1) or "", t)
    t = _MD_LINK.sub(r"\1", t)
    t = _MD_HEADING.sub("", t)
    t = _MD_CHECKBOX.sub(r"\1", t)
    t = _MD_BOLD.sub(lambda m: m.group(1) or m.group(2) or "", t)
    t = _MD_ITALIC.sub(lambda m: m.group(1) or m.group(2) or "", t)
    t = _MD_INLINE_CODE.sub(r"\1", t)
    t = t.replace("|", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def enrich_spoken_script(
    text: str,
    *,
    enabled: bool = True,
    sentence_pause_ms: int = 380,
    paragraph_pause_ms: int = 700,
    disclosure_pause_ms: int = 550,
) -> str:
    """在口播文本中插入 [pause:N]；已有 {{pause:N}} / [pause:N] 保留。"""
    if not enabled:
        return text.strip()

    raw = text.strip()
    raw = _EXPLICIT_PAUSE.sub(lambda m: f"[pause:{m.group(1)}]", raw)

    # 披露后的省略号 → 可计量停顿
    raw = re.sub(
        r"(。)\s*……+\s*",
        rf"\1[pause:{disclosure_pause_ms}]",
        raw,
        count=1,
    )
    raw = _ELLIPSIS.sub("……", raw)

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", raw) if p.strip()]
    if not paragraphs:
        return raw

    enriched = [_inject_sentence_pauses(p, sentence_pause_ms) for p in paragraphs]
    joiner = f"[pause:{paragraph_pause_ms}]"
    return joiner.join(enriched)


def _inject_sentence_pauses(para: str, sentence_pause_ms: int) -> str:
    """句末标点后插入停顿；已紧跟 [pause:] 则不重复；去掉文末多余 pause。"""

    def repl(match: re.Match[str]) -> str:
        punct = match.group(1)
        end = match.end()
        rest = para[end : end + 20]
        if rest.lstrip().startswith("[pause:"):
            return punct
        return f"{punct}[pause:{sentence_pause_ms}]"

    out = _SENTENCE_END.sub(repl, para)
    out = re.sub(r"\[pause:\d+\]\s*$", "", out)
    return _merge_adjacent_pauses(out)


def _merge_adjacent_pauses(text: str) -> str:
    pattern = re.compile(r"\[pause:(\d+)\]\s*\[pause:(\d+)\]")
    prev = None
    while prev != text:
        prev = text
        text = pattern.sub(
            lambda m: f"[pause:{max(int(m.group(1)), int(m.group(2)))}]", text
        )
    return text


def parse_prosody_segments(text: str) -> list[ProsodySegment]:
    """将含 [pause:N] 的文本切成「语音段 + 段后静音」。"""
    if not text.strip():
        return []

    tokens = _INTERNAL_PAUSE.split(text)
    segments: list[ProsodySegment] = []
    i = 0
    while i < len(tokens):
        chunk = tokens[i]
        i += 1
        pause_ms = 0
        if i < len(tokens) and tokens[i].isdigit():
            pause_ms = int(tokens[i])
            i += 1
        cleaned = chunk.strip()
        if not cleaned and pause_ms <= 0:
            continue
        if not cleaned or not is_speakable(cleaned):
            # 空段或纯符号（如 Markdown ---）并入上一段停顿，不送 TTS
            if segments and pause_ms > 0:
                prev = segments[-1]
                segments[-1] = ProsodySegment(
                    text=prev.text,
                    pause_after_ms=max(prev.pause_after_ms, pause_ms),
                )
            continue
        segments.append(ProsodySegment(text=cleaned, pause_after_ms=pause_ms))
    return segments


def strip_pause_markers(text: str) -> str:
    """导出口播全文给人读时去掉机器标记。"""
    t = _EXPLICIT_PAUSE.sub(" ", text)
    t = _INTERNAL_PAUSE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()
