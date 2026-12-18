"""书籍封面：EPUB 封面校验与本地模板封面生成。"""

from __future__ import annotations

import hashlib
import io
import os
import re
from functools import lru_cache
from pathlib import Path

_COVER_SIZE = (1200, 1600)
_PALETTES: tuple[tuple[tuple[int, int, int], ...], ...] = (
    ((16, 42, 52), (28, 86, 82), (224, 188, 120), (247, 243, 232), (196, 214, 206)),
    ((48, 20, 32), (104, 42, 52), (230, 184, 122), (255, 246, 238), (226, 194, 196)),
    ((22, 28, 58), (62, 72, 128), (242, 198, 124), (247, 246, 255), (198, 204, 232)),
    ((22, 42, 32), (58, 92, 62), (228, 204, 142), (246, 248, 240), (196, 214, 198)),
    ((90, 52, 42), (156, 98, 72), (250, 224, 176), (255, 248, 238), (238, 208, 188)),
    ((50, 28, 58), (104, 60, 92), (236, 196, 148), (252, 244, 252), (222, 198, 220)),
    ((30, 44, 60), (78, 104, 126), (238, 204, 144), (244, 248, 252), (202, 216, 228)),
    ((44, 50, 32), (92, 102, 64), (240, 214, 152), (249, 248, 238), (212, 216, 192)),
)
_FONT_CANDIDATES: tuple[str, ...] = (
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
)


def cover_filename_for(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "cover.png"
    if data.startswith(b"\xff\xd8\xff"):
        return "cover.jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "cover.webp"
    return ""


def normalize_cover_image(
    data: bytes, *, max_bytes: int
) -> tuple[bytes, str] | None:
    if not data:
        return None
    filename = cover_filename_for(data)
    if filename and len(data) <= max_bytes:
        return data, filename
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            if img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            ):
                rgba = img.convert("RGBA")
                out = Image.new("RGB", rgba.size, (255, 255, 255))
                out.paste(rgba, mask=rgba.split()[3])
            else:
                out = img.convert("RGB")
            out.thumbnail((2400, 2400))
            for quality in (90, 82, 74, 66):
                buf = io.BytesIO()
                out.save(buf, "JPEG", quality=quality, optimize=True)
                value = buf.getvalue()
                if len(value) <= max_bytes:
                    return value, "cover.jpg"
    except Exception:
        return None
    return None


@lru_cache(maxsize=1)
def _find_font_path() -> str:
    override = (os.getenv("COVER_FONT_PATH") or "").strip()
    candidates = (override,) if override else ()
    for path in candidates + _FONT_CANDIDATES:
        if path and Path(path).is_file():
            return path
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.suffix.lower() in {".ttc", ".otf", ".ttf"} and path.is_file():
                return str(path)
    return ""


@lru_cache(maxsize=32)
def _load_font(size: int):
    from PIL import ImageFont

    path = _find_font_path()
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default(size=size)


def _lerp(a: int, b: int, ratio: float) -> int:
    return max(0, min(255, int(round(a + (b - a) * ratio))))


def _wrap_text(draw, text: str, font, max_width: float) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*|\s+|.", text)
    lines: list[str] = []
    current = ""
    for token in tokens:
        if token.isspace():
            if current and not current.endswith(" "):
                current += " "
            continue
        candidate = current + token
        if draw.textlength(candidate.rstrip(), font=font) <= max_width:
            current = candidate
            continue
        if current.strip():
            lines.append(current.rstrip())
            current = ""
        if draw.textlength(token, font=font) <= max_width:
            current = token
        else:
            for char in token:
                cand = current + char
                if current and draw.textlength(cand, font=font) > max_width:
                    lines.append(current)
                    current = char
                else:
                    current = cand
    if current.strip():
        lines.append(current.rstrip())
    return lines


def _fit_title(draw, title: str, max_width: float, max_lines: int = 4):
    for size in range(124, 43, -4):
        font = _load_font(size)
        lines = _wrap_text(draw, title, font, max_width)
        if len(lines) <= max_lines and all(
            draw.textlength(line, font=font) <= max_width for line in lines
        ):
            return font, lines
    font = _load_font(44)
    lines = _wrap_text(draw, title, font, max_width)[:max_lines]
    if lines and len(lines) == max_lines and len("".join(lines)) < len(title):
        lines[-1] = lines[-1].rstrip("，。,. ") + "…"
    return font, lines


def generate_template_cover(
    title: str, *, author: str = "", narrator: str = ""
) -> tuple[bytes, str]:
    from PIL import Image, ImageDraw

    clean_title = " ".join((title or "未命名").split())[:160]
    clean_author = " ".join((author or "").split())[:80]
    seed = hashlib.sha256(f"{clean_title}|{clean_author}".encode("utf-8")).hexdigest()
    palette = _PALETTES[int(seed[:8], 16) % len(_PALETTES)]
    top, bottom, accent, text_color, muted = palette

    width, height = _COVER_SIZE
    img = Image.new("RGB", (width, height), top)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        ratio = y / max(1, height - 1)
        draw.line(
            [(0, y), (width, y)],
            fill=(
                _lerp(top[0], bottom[0], ratio),
                _lerp(top[1], bottom[1], ratio),
                _lerp(top[2], bottom[2], ratio),
            ),
        )

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.ellipse((760, -180, 1380, 440), fill=accent + (34,))
    od.ellipse((-220, 1080, 440, 1740), fill=accent + (30,))
    od.ellipse((858, 118, 1200, 460), outline=accent + (70,), width=4)
    od.polygon(
        [(0, 1300), (width, 1080), (width, 1210), (0, 1430)],
        fill=accent + (22,),
    )
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    margin = 96
    max_text_width = width - margin * 2
    draw.rectangle(
        (margin, margin, width - margin, height - margin),
        outline=accent,
        width=3,
    )

    label_font = _load_font(34)
    label = "AI 有声书"
    draw.text((margin + 34, margin + 42), label, font=label_font, fill=accent)
    draw.line(
        [(margin + 34, margin + 102), (margin + 34 + 150, margin + 102)],
        fill=accent,
        width=3,
    )

    title_font, title_lines = _fit_title(
        draw, clean_title, max_text_width - 68
    )
    title_size = getattr(title_font, "size", 88)
    line_height = int(title_size * 1.34)
    block_height = line_height * max(1, len(title_lines))
    title_y = max(340, (height - block_height) // 2 - 90)
    cursor_y = title_y
    for line in title_lines:
        draw.text(
            (margin + 34, cursor_y),
            line,
            font=title_font,
            fill=text_color,
            stroke_width=1,
            stroke_fill=text_color,
        )
        cursor_y += line_height

    divider_y = min(height - 460, cursor_y + 44)
    draw.line(
        [(margin + 34, divider_y), (margin + 250, divider_y)],
        fill=accent,
        width=4,
    )

    info_y = divider_y + 40
    if clean_author:
        author_font = _load_font(42)
        for line in _wrap_text(draw, clean_author, author_font, max_text_width - 68)[:2]:
            draw.text((margin + 34, info_y), line, font=author_font, fill=muted)
            info_y += 54

    footer_font = _load_font(32)
    footer = f"数字人朗读 · {narrator}" if narrator else "AI 合成有声书"
    draw.text(
        (margin + 34, height - margin - 74),
        footer[:48],
        font=footer_font,
        fill=muted,
    )
    draw.text(
        (width - margin - 34 - draw.textlength("●", font=footer_font), height - margin - 74),
        "●",
        font=footer_font,
        fill=accent,
    )

    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, optimize=True)
    return buf.getvalue(), "cover.jpg"
