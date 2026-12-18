"""整本书导入：自动章节拆分 → 落盘章节文稿 → 批量入队。"""

from __future__ import annotations

import io
import json
import posixpath
import re
import shutil
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, ClassVar

from app import config as app_config
from app.config import ALLOWED_RIGHTS
from app.security import (
    PathSecurityError,
    validate_book_id,
    validate_episode_id,
    validate_ip_id,
)
from app.services.batch import enqueue_batch, expected_audio_exists
from app.services.fs_utils import atomic_write_bytes, atomic_write_text
from app.store import job_store

MAX_BOOK_BYTES = 30 * 1024 * 1024
_MAX_CHAPTERS = 2000
_MAX_ZIP_ENTRY_BYTES = 20 * 1024 * 1024
_MAX_ZIP_ENTRIES = 5000
_MAX_ZIP_TOTAL_BYTES = 128 * 1024 * 1024
_MAX_ZIP_RATIO = 200

_TEXT_SUFFIXES = {".txt", ".text"}
_MARKDOWN_SUFFIXES = {".md", ".markdown"}
_EPUB_SUFFIXES = {".epub"}
_DOCX_SUFFIXES = {".docx"}
SUPPORTED_BOOK_SUFFIXES = (
    _TEXT_SUFFIXES | _MARKDOWN_SUFFIXES | _EPUB_SUFFIXES | _DOCX_SUFFIXES
)

_BOOK_ID_RE = re.compile(r"^[\w.\-\u4e00-\u9fff]{1,100}$", re.UNICODE)
_ATX_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CN_NUM = r"[零〇一二三四五六七八九十百千万亿两0-9０-９]+"
_CHAPTER_PATTERNS = (
    re.compile(rf"^第\s*{_CN_NUM}\s*[章回卷节篇部集].*$"),
    re.compile(rf"^(?:卷|篇|部)\s*{_CN_NUM}(?:\s|[:：、.．\-—]|$).*$"),
    re.compile(
        r"^(?:序章|序言|序|前言|引言|引子|楔子|尾声|后记|番外|附录|终章)"
        r"(?:\s|[:：、.．\-—]|$).*$"
    ),
    re.compile(
        r"^(?:chapter|part)\s+(?:[0-9０-９]+|[ivxlcdm]+)"
        r"(?:\s|[:：、.．\-—]|$).*$",
        re.IGNORECASE,
    ),
)


class BookImportError(ValueError):
    """整本导入的可预期错误（格式/权利/内容校验）。"""


class BookBusyError(BookImportError):
    """书籍仍有排队/合成中的任务，暂不能删除。"""


class BookChapterBusyError(BookImportError):
    """章节仍有排队/合成中的任务，暂不能编辑正文。"""


@dataclass
class BookChapter:
    title: str
    body: str


@dataclass
class ParsedBook:
    title: str
    source_format: str
    chapters: list[BookChapter] = field(default_factory=list)


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _is_plain_heading(line: str) -> bool:
    text = line.strip()
    if not text or len(text) > 50:
        return False
    if text[-1] in "。！？；，,;.!?":
        return False
    return any(p.match(text) for p in _CHAPTER_PATTERNS)


def _clean_markdown_body(lines: list[str]) -> str:
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        m = _ATX_RE.match(stripped)
        if m:
            out.append(m.group(2).strip())
        else:
            out.append(line.rstrip())
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_plain_text(text: str, default_title: str) -> list[BookChapter]:
    lines = text.splitlines()
    heading_idx = [i for i, line in enumerate(lines) if _is_plain_heading(line)]
    if not heading_idx:
        body = text.strip()
        return [BookChapter(default_title or "正文", body)] if body else []

    chapters: list[BookChapter] = []
    pre = "\n".join(lines[: heading_idx[0]]).strip()
    if len(re.sub(r"\s+", "", pre)) >= 30:
        chapters.append(BookChapter("前言", pre))

    for pos, idx in enumerate(heading_idx):
        end = heading_idx[pos + 1] if pos + 1 < len(heading_idx) else len(lines)
        title = lines[idx].strip()
        body = "\n".join(lines[idx + 1 : end]).strip()
        if body:
            chapters.append(BookChapter(title, body))
    return chapters


def _split_markdown(text: str, default_title: str) -> list[BookChapter]:
    lines = text.splitlines()
    headings: list[tuple[int, int, str]] = []
    in_fence = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _ATX_RE.match(stripped)
        if m:
            headings.append((i, len(m.group(1)), m.group(2).strip()))

    if not headings:
        return _split_plain_text(text, default_title)

    counts: dict[int, int] = {}
    for _, level, _ in headings:
        counts[level] = counts.get(level, 0) + 1
    chosen = next((lvl for lvl in sorted(counts) if counts[lvl] >= 2), None)

    if chosen is None:
        idx, _, htext = headings[0]
        after = _clean_markdown_body(lines[idx + 1 :])
        if not after:
            after = _clean_markdown_body(lines[:idx])
        if not after:
            return []
        plain = _split_plain_text(after, htext)
        if len(plain) > 1:
            return plain
        return [BookChapter(htext, after)]

    matched = [h for h in headings if h[1] == chosen]
    chapters: list[BookChapter] = []
    pre_lines = lines[: matched[0][0]]
    pre_body = _clean_markdown_body(
        [ln for ln in pre_lines if not _ATX_RE.match(ln.strip())]
    )
    if len(re.sub(r"\s+", "", pre_body)) >= 30:
        chapters.append(BookChapter("前言", pre_body))

    for pos, (idx, _, title) in enumerate(matched):
        end = matched[pos + 1][0] if pos + 1 < len(matched) else len(lines)
        body = _clean_markdown_body(lines[idx + 1 : end])
        if body:
            chapters.append(BookChapter(title, body))
    if not chapters:
        fallback = _clean_markdown_body(lines)
        if fallback:
            chapters.append(BookChapter(default_title or "正文", fallback))
    return chapters


class _HtmlToMarkdown(HTMLParser):
    _SKIP: ClassVar[frozenset[str]] = frozenset(
        {"script", "style", "head", "noscript"}
    )
    _BLOCK: ClassVar[frozenset[str]] = frozenset(
        {
            "p",
            "div",
            "section",
            "article",
            "li",
            "tr",
            "blockquote",
            "pre",
            "br",
            "hr",
            "table",
        }
    )
    _HEADINGS: ClassVar[dict[str, int]] = {f"h{i}": i for i in range(1, 7)}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._buf: list[str] = []
        self._heading = 0
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in self._SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in self._HEADINGS:
            self._flush()
            self._heading = self._HEADINGS[tag]
            return
        if tag in self._BLOCK:
            self._flush()

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag.lower() in self._BLOCK:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self._SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in self._HEADINGS:
            self._emit_heading()
            return
        if tag in self._BLOCK:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._buf.append(data)

    def _take(self) -> str:
        text = " ".join("".join(self._buf).split())
        self._buf = []
        return text

    def _flush(self) -> None:
        if self._heading:
            return
        text = self._take()
        if text:
            self.parts.append(text)

    def _emit_heading(self) -> None:
        text = self._take()
        level = self._heading or 1
        self._heading = 0
        if text:
            self.parts.append("#" * level + " " + text)

    def markdown(self) -> str:
        self._flush()
        return "\n\n".join(self.parts)


def _html_to_markdown(html_text: str) -> str:
    parser = _HtmlToMarkdown()
    parser.feed(html_text)
    parser.close()
    return parser.markdown()


def _html_title(html_text: str) -> str:
    m = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", html_text, re.IGNORECASE | re.DOTALL)
    if not m:
        m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.IGNORECASE | re.DOTALL)
    if not m:
        return ""
    text = re.sub(r"<[^>]+>", " ", m.group(1))
    return " ".join(text.split())[:80]


_XML_ENTITY_RE = re.compile(rb"<!\s*ENTITY\b", re.IGNORECASE)


def _strip_doctype(raw: bytes) -> bytes:
    """移除 DOCTYPE（含内部子集）但拒绝非法结构；实体引用不会在校验中展开。"""
    lower = raw.lower()
    out = bytearray()
    pos = 0
    size = len(raw)
    while pos < size:
        idx = lower.find(b"<!doctype", pos)
        if idx < 0:
            out.extend(raw[pos:])
            break
        after = idx + 9
        if after >= size or raw[after : after + 1] not in b" \t\r\n[>":
            out.extend(raw[pos:after])
            pos = after
            continue
        out.extend(raw[pos:idx])
        out.append(0x20)
        j = after
        quote = b""
        bracket = 0
        closed = False
        while j < size:
            ch = raw[j : j + 1]
            if quote:
                if ch == quote:
                    quote = b""
                j += 1
                continue
            if ch in (b'"', b"'"):
                quote = ch
                j += 1
                continue
            if ch == b"[":
                bracket += 1
            elif ch == b"]" and bracket > 0:
                bracket -= 1
            elif ch == b">" and bracket == 0:
                j += 1
                closed = True
                break
            j += 1
        if not closed:
            raise BookImportError("XML 包含不允许的 DTD/ENTITY 声明")
        pos = j
    return bytes(out)


def _safe_xml_root(raw: bytes) -> ET.Element:
    """兼容旧版 EPUB 的 DOCTYPE，但不允许外部实体/遗留 ENTITY 声明。"""
    cleaned = _strip_doctype(raw)
    if _XML_ENTITY_RE.search(cleaned):
        raise BookImportError("XML 包含不允许的 DTD/ENTITY 声明")
    try:
        return ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise BookImportError("XML 解析失败") from exc


def _open_zip(data: bytes, label: str) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise BookImportError(f"{label} 文件损坏或不是合法 zip") from exc
    infos = zf.infolist()
    if len(infos) > _MAX_ZIP_ENTRIES:
        zf.close()
        raise BookImportError(f"{label} 压缩包条目过多（上限 {_MAX_ZIP_ENTRIES}）")
    total = 0
    for info in infos:
        if info.file_size > _MAX_ZIP_ENTRY_BYTES:
            zf.close()
            raise BookImportError(f"{label} 内部文件过大: {info.filename}")
        if (
            info.file_size > 1024 * 1024
            and info.compress_size > 0
            and info.file_size / info.compress_size > _MAX_ZIP_RATIO
        ):
            zf.close()
            raise BookImportError(f"{label} 压缩比异常，已拒绝解压: {info.filename}")
        total += max(0, int(info.file_size))
        if total > _MAX_ZIP_TOTAL_BYTES:
            zf.close()
            raise BookImportError(
                f"{label} 解压后总体积过大（上限 {_MAX_ZIP_TOTAL_BYTES // (1024 * 1024)} MB）"
            )
    return zf


def _zip_read(zf: zipfile.ZipFile, name: str) -> bytes:
    info = zf.getinfo(name)
    if info.file_size > _MAX_ZIP_ENTRY_BYTES:
        raise BookImportError(f"EPUB/DOCX 内部文件过大: {name}")
    if (
        info.file_size > 1024 * 1024
        and info.compress_size > 0
        and info.file_size / info.compress_size > _MAX_ZIP_RATIO
    ):
        raise BookImportError(f"EPUB/DOCX 压缩比异常: {name}")
    try:
        return zf.read(name)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise BookImportError("EPUB/DOCX 内部文件读取失败") from exc


def _extract_epub(data: bytes, fallback_title: str) -> tuple[str, str]:
    zf = _open_zip(data, "EPUB")
    with zf:
        names = set(zf.namelist())
        opf_path = ""
        if "META-INF/container.xml" in names:
            container = _safe_xml_root(_zip_read(zf, "META-INF/container.xml"))
            rootfile = container.find(
                ".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile"
            )
            if rootfile is not None:
                opf_path = rootfile.get("full-path") or ""

        book_title = ""
        spine_docs: list[str] = []
        if opf_path and opf_path in names:
            opf = _safe_xml_root(_zip_read(zf, opf_path))
            ns = {
                "opf": "http://www.idpf.org/2007/opf",
                "dc": "http://purl.org/dc/elements/1.1/",
            }
            title_el = opf.find(".//dc:title", ns)
            if title_el is not None and (title_el.text or "").strip():
                book_title = title_el.text.strip()
            manifest: dict[str, tuple[str, str]] = {}
            for item in opf.findall(".//opf:manifest/opf:item", ns):
                item_id = item.get("id") or ""
                href = item.get("href") or ""
                media = (item.get("media-type") or "").lower()
                if item_id and href:
                    manifest[item_id] = (href, media)
            opf_dir = posixpath.dirname(opf_path)
            for ref in opf.findall(".//opf:spine/opf:itemref", ns):
                idref = ref.get("idref") or ""
                item = manifest.get(idref)
                if not item:
                    continue
                href, media = item
                if media and "html" not in media and "xml" not in media:
                    continue
                target = posixpath.normpath(posixpath.join(opf_dir, href))
                if target.startswith("../") or target not in names:
                    continue
                raw = _zip_read(zf, target)
                if target.lower().endswith((".xhtml", ".html", ".htm", ".xml")):
                    html_text = _decode_text(raw)
                else:
                    continue
                md = _html_to_markdown(html_text)
                if not md.strip():
                    continue
                has_heading = any(
                    _ATX_RE.match(ln.strip()) for ln in md.splitlines()
                )
                if not has_heading:
                    doc_title = _html_title(html_text) or f"第{len(spine_docs) + 1}章"
                    md = f"# {doc_title}\n\n{md}"
                spine_docs.append(md)

        if not spine_docs:
            html_names = sorted(
                n
                for n in names
                if n.lower().endswith((".xhtml", ".html", ".htm"))
                and not n.startswith("__MACOSX/")
            )
            for name in html_names[:200]:
                html_text = _decode_text(_zip_read(zf, name))
                md = _html_to_markdown(html_text)
                if not md.strip():
                    continue
                has_heading = any(_ATX_RE.match(ln.strip()) for ln in md.splitlines())
                if not has_heading:
                    doc_title = _html_title(html_text) or f"第{len(spine_docs) + 1}章"
                    md = f"# {doc_title}\n\n{md}"
                spine_docs.append(md)
        if not spine_docs:
            raise BookImportError("EPUB 中未解析到正文内容")
        return book_title or fallback_title, "\n\n".join(spine_docs)


def _docx_heading_level(style: str) -> int:
    value = (style or "").strip().lower()
    if not value:
        return 0
    if value in {"title", "标题"}:
        return 1
    m = re.search(r"(?:heading|标题)\s*([1-6])", value)
    if m:
        return int(m.group(1))
    if value in {str(i) for i in range(1, 7)}:
        return int(value)
    return 0


def _extract_docx(data: bytes) -> str:
    zf = _open_zip(data, "DOCX")
    with zf:
        if "word/document.xml" not in zf.namelist():
            raise BookImportError("DOCX 缺少 word/document.xml")
        root = _safe_xml_root(_zip_read(zf, "word/document.xml"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    blocks: list[str] = []
    for para in root.iter(w + "p"):
        text = "".join(node.text or "" for node in para.iter(w + "t")).strip()
        if not text:
            continue
        style = ""
        p_pr = para.find(w + "pPr")
        if p_pr is not None:
            p_style = p_pr.find(w + "pStyle")
            if p_style is not None:
                style = p_style.get(w + "val") or ""
        level = _docx_heading_level(style)
        blocks.append(("#" * level + " " + text) if level else text)
    return "\n\n".join(blocks)


def split_book_bytes(filename: str, data: bytes) -> ParsedBook:
    if not data:
        raise BookImportError("上传文件为空")
    if len(data) > MAX_BOOK_BYTES:
        raise BookImportError(
            f"整本文件不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB"
        )
    suffix = Path(filename or "").suffix.lower()
    if suffix not in SUPPORTED_BOOK_SUFFIXES:
        raise BookImportError("仅支持 TXT / Markdown / EPUB / DOCX")

    title = Path(filename or "book").stem or "book"
    if suffix in _EPUB_SUFFIXES:
        title, markdown = _extract_epub(data, title)
        chapters = _split_markdown(markdown, title)
    elif suffix in _DOCX_SUFFIXES:
        markdown = _extract_docx(data)
        chapters = _split_markdown(markdown, title)
    elif suffix in _MARKDOWN_SUFFIXES:
        chapters = _split_markdown(_decode_text(data), title)
    else:
        chapters = _split_plain_text(_decode_text(data), title)

    cleaned = [
        BookChapter(title=(ch.title or f"第{i + 1}章").strip(), body=ch.body.strip())
        for i, ch in enumerate(chapters)
        if ch.body.strip()
    ]
    if not cleaned:
        raise BookImportError("未解析到可朗读的正文内容")
    if len(cleaned) > _MAX_CHAPTERS:
        raise BookImportError(f"章节过多（上限 {_MAX_CHAPTERS} 章）")
    return ParsedBook(
        title=title.strip() or "未命名",
        source_format=suffix.lstrip("."),
        chapters=cleaned,
    )


def _slug(text: str, fallback: str, max_len: int = 30) -> str:
    value = re.sub(r"[^\w\u4e00-\u9fff]+", "-", text or "", flags=re.UNICODE)
    value = re.sub(r"-{2,}", "-", value).strip("-_")
    value = value[:max_len].strip("-_")
    return value or fallback


def _yaml_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _books_root() -> Path:
    return app_config.UPLOAD_DIR / "books"


def _book_dir(ip_id: str, book_id: str) -> Path:
    try:
        safe_ip = validate_ip_id(ip_id)
        safe_book = validate_book_id(book_id)
    except PathSecurityError as exc:
        raise BookImportError(str(exc)) from exc
    return _books_root() / safe_ip / safe_book


def save_book(
    data: bytes,
    filename: str,
    *,
    ip_id: str,
    rights_kind: str,
    rights_source: str = "",
) -> dict[str, Any]:
    kind = (rights_kind or "").strip().lower()
    if kind not in ALLOWED_RIGHTS:
        raise BookImportError(
            "整本导入需声明有效权利 kind（original / public_domain / licensed）"
        )
    source = (rights_source or "").strip() or "整本导入"
    parsed = split_book_bytes(filename, data)

    stamp = datetime.now(UTC).strftime("%m%d-%H%M%S")
    book_id = f"{_slug(parsed.title, 'book', 24)}-{stamp}-{uuid.uuid4().hex[:6]}"
    book_dir = _book_dir(ip_id, book_id)
    book_dir.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        chapters_meta: list[dict[str, Any]] = []
        for idx, chapter in enumerate(parsed.chapters, start=1):
            title_slug = _slug(chapter.title, "chapter", 36)
            episode_id = f"ch{idx:03d}-{title_slug}"
            path = book_dir / f"{episode_id}.md"
            content = (
                "---\n"
                f"episode_id: {_yaml_str(episode_id)}\n"
                f"title: {_yaml_str(chapter.title)}\n"
                "rights:\n"
                f"  kind: {kind}\n"
                f"  source: {_yaml_str(source)}\n"
                f"book_id: {_yaml_str(book_id)}\n"
                f"chapter_index: {idx}\n"
                "---\n\n"
                f"{chapter.body.rstrip()}\n"
            )
            atomic_write_text(path, content)
            chapters_meta.append(
                {
                    "index": idx,
                    "episode_id": episode_id,
                    "title": chapter.title,
                    "chars": len(chapter.body),
                    "manuscript_path": str(path.resolve()),
                    "filename": path.name,
                }
            )

        meta: dict[str, Any] = {
            "book_id": book_id,
            "ip_id": ip_id,
            "title": parsed.title,
            "source_filename": Path(filename).name,
            "source_format": parsed.source_format,
            "rights": {"kind": kind, "source": source},
            "created_at": datetime.now(UTC).isoformat(),
            "chapter_count": len(chapters_meta),
            "chapters": chapters_meta,
            "book_dir": str(book_dir.resolve()),
        }
        atomic_write_text(
            book_dir / "book.json",
            json.dumps(meta, ensure_ascii=False, indent=2),
        )
        created = True
        return meta
    except BaseException:
        if not created:
            shutil.rmtree(book_dir, ignore_errors=True)
        raise


def load_book(ip_id: str, book_id: str) -> dict[str, Any]:
    book_dir = _book_dir(ip_id, book_id)
    meta_path = book_dir / "book.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"未找到书籍 {ip_id}/{book_id}")
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BookImportError(f"book.json 损坏: {ip_id}/{book_id}") from exc
    if not isinstance(data, dict):
        raise BookImportError(f"book.json 格式错误: {ip_id}/{book_id}")
    return data


_COVER_FILES: tuple[tuple[str, str], ...] = (
    ("cover.png", "image/png"),
    ("cover.jpg", "image/jpeg"),
    ("cover.jpeg", "image/jpeg"),
    ("cover.webp", "image/webp"),
)


def cover_info(ip_id: str, book_id: str) -> dict[str, str] | None:
    """返回书籍封面文件与媒体类型（只接受书目录下约定文件名，防路径穿越）。"""
    book_dir = _book_dir(ip_id, book_id)
    try:
        root = book_dir.resolve()
    except OSError:
        return None
    for filename, media in _COVER_FILES:
        candidate = book_dir / filename
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_relative_to(root) and resolved.is_file():
            try:
                version = str(int(resolved.stat().st_mtime_ns))
            except OSError:
                version = ""
            return {
                "filename": filename,
                "media_type": media,
                "path": str(resolved),
                "version": version,
            }
    return None


def _cover_fields(ip_id: str, book_id: str) -> dict[str, Any]:
    info = cover_info(ip_id, book_id)
    if not info:
        return {
            "has_cover": False,
            "cover_url": "",
            "cover_filename": "",
            "cover_version": "",
        }
    return {
        "has_cover": True,
        "cover_url": f"/api/books/{ip_id}/{book_id}/cover",
        "cover_filename": info["filename"],
        "cover_version": info.get("version", ""),
    }


def _cover_filename_for(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "cover.png"
    if data.startswith(b"\xff\xd8\xff"):
        return "cover.jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "cover.webp"
    raise BookImportError("封面仅支持 PNG / JPG / WebP 图片")


def save_cover(ip_id: str, book_id: str, data: bytes) -> dict[str, Any]:
    """上传或更换已有书籍的封面图片（原子替换，自动清理旧格式封面）。"""
    if not data:
        raise BookImportError("封面图片为空")
    if len(data) > app_config.MAX_BOOK_COVER_BYTES:
        raise BookImportError(
            f"封面图片不能超过 {app_config.MAX_BOOK_COVER_BYTES // (1024 * 1024)} MB"
        )
    load_book(ip_id, book_id)
    filename = _cover_filename_for(data)
    book_dir = _book_dir(ip_id, book_id)
    atomic_write_bytes(book_dir / filename, data)
    for other, _ in _COVER_FILES:
        if other != filename:
            (book_dir / other).unlink(missing_ok=True)
    return {
        "ok": True,
        **_cover_fields(ip_id, book_id),
        "size_bytes": len(data),
    }


_FRONT_MATTER_EDIT_RE = re.compile(
    r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL
)


def _clean_edit_title(value: str | None, field: str, max_len: int = 200) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise BookImportError(f"{field}不能为空")
    if len(text) > max_len:
        raise BookImportError(f"{field}不能超过 {max_len} 个字符")
    return text


def _replace_frontmatter_field(front: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^{re.escape(key)}[ \t]*:.*$", re.MULTILINE)
    line = f"{key}: {value}"
    if pattern.search(front):
        return pattern.sub(lambda _m: line, front, count=1)
    return front + ("\n" if front else "") + line


def _updated_manuscript_text(
    path: Path, *, title: str, chapter_index: int
) -> str:
    text = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER_EDIT_RE.match(text)
    if not match:
        raise BookImportError(f"章节文稿格式异常：{path.name}")
    front = match.group(1)
    front = _replace_frontmatter_field(
        front, "title", _yaml_str(title)
    )
    front = _replace_frontmatter_field(
        front, "chapter_index", str(int(chapter_index))
    )
    return "---\n" + front + "\n---\n" + text[match.end() :]


def _chapter_entry(meta: dict[str, Any], episode_id: str) -> tuple[dict[str, Any], Path]:
    try:
        safe_episode = validate_episode_id(episode_id)
    except PathSecurityError as exc:
        raise BookImportError(str(exc)) from exc
    for ch in meta.get("chapters") or []:
        if isinstance(ch, dict) and str(ch.get("episode_id") or "") == safe_episode:
            raw = str(ch.get("manuscript_path") or "")
            if not raw:
                raise BookImportError("章节文稿路径缺失")
            path = Path(raw)
            if not path.is_file():
                raise BookImportError(f"章节文稿不存在：{ch.get('filename') or safe_episode}")
            return ch, path
    raise FileNotFoundError(f"未找到章节 {safe_episode}")


def _validated_manuscript_path(
    ip_id: str, book_id: str, path: Path
) -> Path:
    book_dir = _book_dir(ip_id, book_id).resolve()
    try:
        resolved = path.resolve()
    except OSError as exc:
        raise BookImportError("章节文稿路径无效") from exc
    if not resolved.is_relative_to(book_dir):
        raise BookImportError("章节文稿路径越界")
    return resolved


def _split_manuscript_body(text: str, filename: str) -> tuple[str, str]:
    match = _FRONT_MATTER_EDIT_RE.match(text)
    if not match:
        raise BookImportError(f"章节文稿格式异常：{filename}")
    return text[: match.end()], text[match.end() :]


def get_chapter_content(
    ip_id: str, book_id: str, episode_id: str
) -> dict[str, Any]:
    meta = load_book(ip_id, book_id)
    ch, raw_path = _chapter_entry(meta, episode_id)
    resolved = _validated_manuscript_path(ip_id, book_id, raw_path)
    _, body = _split_manuscript_body(
        resolved.read_text(encoding="utf-8"), resolved.name
    )
    content = body.strip()
    return {
        "ok": True,
        "ip_id": ip_id,
        "book_id": book_id,
        "episode_id": str(ch.get("episode_id") or ""),
        "title": str(ch.get("title") or ""),
        "filename": str(ch.get("filename") or resolved.name),
        "chars": len(content),
        "content": content,
    }


def update_chapter_content(
    ip_id: str, book_id: str, episode_id: str, content: str
) -> dict[str, Any]:
    """只替换章节正文（保留 frontmatter/权利信息）；章节任务排队或运行中时拒绝。"""
    meta = load_book(ip_id, book_id)
    ch, raw_path = _chapter_entry(meta, episode_id)
    resolved = _validated_manuscript_path(ip_id, book_id, raw_path)
    if not isinstance(content, str):
        raise BookImportError("章节内容格式错误")
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in normalized or re.search(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", normalized):
        raise BookImportError("章节内容包含不允许的控制字符")
    body = normalized.strip()
    if not body:
        raise BookImportError("章节内容不能为空")
    if len(body.encode("utf-8")) > MAX_BOOK_BYTES:
        raise BookImportError(
            f"章节内容不能超过 {MAX_BOOK_BYTES // (1024 * 1024)} MB"
        )

    safe_ip = validate_ip_id(ip_id)
    job_store.link_jobs_to_book(
        ip_id=safe_ip,
        book_id=book_id,
        manuscript_paths=_manifest_paths(meta),
    )
    jobs = job_store.list_jobs(ip_id=safe_ip, book_id=book_id, limit=1000)
    active = any(
        job.get("status") in ("queued", "running")
        for job in _chapter_jobs(_group_jobs(jobs), ch)
    )
    if active:
        raise BookChapterBusyError(
            "该章节正在排队或合成，请等待完成后再编辑内容"
        )

    text = resolved.read_text(encoding="utf-8")
    prefix, _ = _split_manuscript_body(text, resolved.name)
    atomic_write_text(resolved, prefix + body + "\n")

    updated_chapters: list[dict[str, Any]] = []
    for item in meta.get("chapters") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("episode_id") or "") == str(ch.get("episode_id") or ""):
            updated_chapters.append({**item, "chars": len(body)})
        else:
            updated_chapters.append(item)
    updated_meta = {
        **meta,
        "chapters": updated_chapters,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    atomic_write_text(
        _book_dir(ip_id, book_id) / "book.json",
        json.dumps(updated_meta, ensure_ascii=False, indent=2),
    )
    return {
        "ok": True,
        "ip_id": ip_id,
        "book_id": book_id,
        "episode_id": str(ch.get("episode_id") or ""),
        "title": str(ch.get("title") or ""),
        "chars": len(body),
    }


def update_book(
    ip_id: str,
    book_id: str,
    *,
    title: str | None = None,
    chapters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """修改书籍名称、章节名称与顺序；保持 episode_id/文件名不变以保留音频关联。"""
    meta = load_book(ip_id, book_id)
    book_dir = _book_dir(ip_id, book_id).resolve()
    new_book_title = (
        _clean_edit_title(title, "书籍名称")
        if title is not None
        else str(meta.get("title") or "").strip() or book_id
    )
    existing = [ch for ch in (meta.get("chapters") or []) if isinstance(ch, dict)]
    by_episode = {
        str(ch.get("episode_id") or ""): ch for ch in existing if ch.get("episode_id")
    }
    if len(by_episode) != len(existing):
        raise BookImportError("书籍章节元数据异常，请重新导入")

    updates_by_episode: dict[str, str] = {}
    if chapters is not None:
        ordered_ids: list[str] = []
        for item in chapters:
            if not isinstance(item, dict):
                raise BookImportError("章节更新格式错误")
            episode_id = str(item.get("episode_id") or "").strip()
            if not episode_id:
                raise BookImportError("章节缺少 episode_id")
            if episode_id in updates_by_episode:
                raise BookImportError("章节列表包含重复章节")
            if episode_id not in by_episode:
                raise BookImportError("章节列表与书籍不匹配，请刷新后重试")
            updates_by_episode[episode_id] = _clean_edit_title(
                item.get("title"), "章节名称"
            )
            ordered_ids.append(episode_id)
        missing = [ep for ep in by_episode if ep not in updates_by_episode]
        if missing:
            raise BookImportError("章节列表不完整，请刷新后重试")
        ordered_existing = [by_episode[ep] for ep in ordered_ids]
    else:
        ordered_existing = existing

    writes: list[tuple[Path, str]] = []
    updated_chapters: list[dict[str, Any]] = []
    for idx, ch in enumerate(ordered_existing, start=1):
        episode_id = str(ch.get("episode_id") or "")
        old_index_raw = ch.get("index")
        try:
            old_index = int(old_index_raw) if old_index_raw is not None else 0
        except (TypeError, ValueError):
            old_index = 0
        old_title = str(ch.get("title") or episode_id)
        if chapters is not None:
            new_title = updates_by_episode[episode_id]
        else:
            new_title = old_title
        raw_path = str(ch.get("manuscript_path") or "")
        manuscript = Path(raw_path)
        if not raw_path or not manuscript.is_file():
            raise BookImportError(f"章节文稿不存在：{ch.get('filename') or episode_id}")
        try:
            resolved = manuscript.resolve()
        except OSError as exc:
            raise BookImportError("章节文稿路径无效") from exc
        if not resolved.is_relative_to(book_dir):
            raise BookImportError("章节文稿路径越界")
        if new_title != old_title or idx != old_index:
            writes.append(
                (
                    resolved,
                    _updated_manuscript_text(
                        resolved, title=new_title, chapter_index=idx
                    ),
                )
            )
        updated_chapters.append(
            {
                **ch,
                "index": idx,
                "title": new_title,
                "manuscript_path": str(resolved),
            }
        )

    for path, content in writes:
        atomic_write_text(path, content)
    updated_meta = {
        **meta,
        "title": new_book_title,
        "chapter_count": len(updated_chapters),
        "chapters": updated_chapters,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    atomic_write_text(
        book_dir / "book.json",
        json.dumps(updated_meta, ensure_ascii=False, indent=2),
    )
    return updated_meta


def _manifest_paths(meta: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for ch in meta.get("chapters") or []:
        raw = str(ch.get("manuscript_path") or "")
        if not raw:
            continue
        paths.append(raw)
        resolved = str(Path(raw).resolve())
        if resolved != raw:
            paths.append(resolved)
    return paths


def _expected_audio_path(ip_id: str, chapter: dict[str, Any]) -> Path | None:
    episode_id = str(chapter.get("episode_id") or "")
    manuscript = str(chapter.get("manuscript_path") or "")
    if not episode_id or not manuscript:
        return None
    out = app_config.EXPORT_DIR / ip_id / episode_id
    stem = Path(manuscript).stem
    for suffix in (".mp3", ".wav", ".m4a"):
        candidate = out / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    for suffix in (".mp3", ".wav", ".m4a"):
        legacy = out / f"episode{suffix}"
        if legacy.is_file():
            return legacy
    return None


def _repair_payload(
    chapter: dict[str, Any], audio_path: Path
) -> dict[str, str]:
    export_dir = audio_path.parent
    guide = export_dir / "netease-upload.md"
    return {
        "episode_id": str(chapter.get("episode_id") or ""),
        "title": str(chapter.get("title") or chapter.get("episode_id") or ""),
        "audio_path": str(audio_path),
        "export_dir": str(export_dir),
        "upload_guide_path": str(guide) if guide.is_file() else "",
    }


def _group_jobs(jobs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for job in jobs:
        grouped.setdefault(str(job.get("manuscript_path") or ""), []).append(job)
    return grouped


def _chapter_jobs(
    groups: dict[str, list[dict[str, Any]]], chapter: dict[str, Any]
) -> list[dict[str, Any]]:
    raw = str(chapter.get("manuscript_path") or "")
    jobs = groups.get(raw)
    if jobs:
        return jobs
    resolved = str(Path(raw).resolve()) if raw else ""
    if resolved and resolved != raw:
        return groups.get(resolved) or []
    return []


def _reconcile_book_jobs(
    ip_id: str, book_id: str, meta: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, int]]:
    """校正任务状态与实际音频文件，并把遗漏 book_id 的任务补关联到书籍。"""
    stats = {"relinked_jobs": 0, "repaired_jobs": 0, "demoted_jobs": 0}
    stats["relinked_jobs"] = job_store.link_jobs_to_book(
        ip_id=ip_id,
        book_id=book_id,
        manuscript_paths=_manifest_paths(meta),
    )
    jobs = job_store.list_jobs(ip_id=ip_id, book_id=book_id, limit=1000)
    groups = _group_jobs(jobs)
    mutated = False

    for ch in meta.get("chapters") or []:
        ch_jobs = _chapter_jobs(groups, ch)
        expected = _expected_audio_path(ip_id, ch)
        has_active = any(
            j.get("status") in ("queued", "running") for j in ch_jobs
        )
        has_real_success = False

        for job in ch_jobs:
            if job.get("status") != "succeeded":
                continue
            raw = str(job.get("audio_path") or "")
            if raw and Path(raw).is_file():
                has_real_success = True
                continue
            if expected is not None:
                job_store.mark_succeeded(job["id"], **_repair_payload(ch, expected))
                stats["repaired_jobs"] += 1
                has_real_success = True
            else:
                job_store.mark_audio_missing_failed(job["id"], raw)
                stats["demoted_jobs"] += 1
            mutated = True

        if not has_active and not has_real_success and expected is not None and ch_jobs:
            latest = ch_jobs[0]
            job_store.mark_succeeded(latest["id"], **_repair_payload(ch, expected))
            stats["repaired_jobs"] += 1
            mutated = True

    if mutated:
        jobs = job_store.list_jobs(ip_id=ip_id, book_id=book_id, limit=1000)
        groups = _group_jobs(jobs)
    return jobs, groups, stats


def _chapter_views(
    ip_id: str,
    meta: dict[str, Any],
    groups: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    views: list[dict[str, Any]] = []
    for ch in meta.get("chapters") or []:
        ch_jobs = _chapter_jobs(groups, ch)
        active = next(
            (j for j in ch_jobs if j.get("status") in ("queued", "running")),
            None,
        )
        succeeded = next(
            (
                j
                for j in ch_jobs
                if j.get("status") == "succeeded"
                and j.get("audio_path")
                and Path(str(j["audio_path"])).is_file()
            ),
            None,
        )
        expected = _expected_audio_path(ip_id, ch)
        latest = ch_jobs[0] if ch_jobs else None

        if active is not None:
            audio_path = str(succeeded.get("audio_path") or "") if succeeded else ""
            export_dir = str(succeeded.get("export_dir") or "") if succeeded else ""
            view = {
                "status": str(active.get("status") or "queued"),
                "job_id": str(active.get("id") or ""),
                "audio_path": audio_path,
                "export_dir": export_dir,
                "error": str(active.get("error") or ""),
                "retry_count": int(active.get("retry_count") or 0),
                "max_retries": int(
                    active["max_retries"]
                    if active.get("max_retries") is not None
                    else 3
                ),
                "next_retry_at": str(active.get("next_retry_at") or ""),
                "trace_id": str(active.get("trace_id") or ""),
            }
        elif succeeded is not None:
            view = {
                "status": "succeeded",
                "job_id": str(succeeded.get("id") or ""),
                "audio_path": str(succeeded.get("audio_path") or ""),
                "export_dir": str(succeeded.get("export_dir") or ""),
                "error": "",
                "retry_count": int(succeeded.get("retry_count") or 0),
                "max_retries": int(
                    succeeded["max_retries"]
                    if succeeded.get("max_retries") is not None
                    else 3
                ),
                "next_retry_at": "",
                "trace_id": str(succeeded.get("trace_id") or ""),
            }
        elif expected is not None:
            view = {
                "status": "succeeded",
                "job_id": str(latest.get("id") or "") if latest else "",
                "audio_path": str(expected),
                "export_dir": str(expected.parent),
                "error": "",
                "retry_count": int((latest or {}).get("retry_count") or 0),
                "max_retries": int((latest or {}).get("max_retries") or 3),
                "next_retry_at": "",
                "trace_id": str((latest or {}).get("trace_id") or ""),
            }
        elif latest is not None:
            error = str(latest.get("error") or "")
            if not error and latest.get("status") == "succeeded":
                error = "音频文件不存在（状态已校正，请重试）"
            view = {
                "status": "failed",
                "job_id": str(latest.get("id") or ""),
                "audio_path": "",
                "export_dir": "",
                "error": error,
                "retry_count": int(latest.get("retry_count") or 0),
                "max_retries": int(
                    latest["max_retries"]
                    if latest.get("max_retries") is not None
                    else 3
                ),
                "next_retry_at": "",
                "trace_id": str(latest.get("trace_id") or ""),
            }
        else:
            view = {
                "status": "pending",
                "job_id": "",
                "audio_path": "",
                "export_dir": "",
                "error": "",
                "retry_count": 0,
                "max_retries": 3,
                "next_retry_at": "",
                "trace_id": "",
            }
        views.append({**ch, **view})
    return views


def _book_detail_with_stats(
    ip_id: str, book_id: str
) -> tuple[dict[str, Any], dict[str, int]]:
    meta = load_book(ip_id, book_id)
    _, groups, stats = _reconcile_book_jobs(ip_id, book_id, meta)
    chapters_view = _chapter_views(ip_id, meta, groups)
    counts = {
        "queued": 0,
        "running": 0,
        "succeeded": 0,
        "failed": 0,
        "pending": 0,
    }
    for ch in chapters_view:
        status = str(ch.get("status") or "pending")
        if status in counts:
            counts[status] += 1
    total = len(chapters_view)
    summary = {
        "queued": counts["queued"],
        "running": counts["running"],
        "succeeded": counts["succeeded"],
        "failed": counts["failed"],
        "pending": counts["pending"],
        "total": total,
        # done = 已成功出音频的章数（勿把排队/失败算进去）
        "done": counts["succeeded"],
        "tracked": counts["queued"]
        + counts["running"]
        + counts["succeeded"]
        + counts["failed"],
    }
    return {
        **meta,
        "chapters": chapters_view,
        "jobs": summary,
        **_cover_fields(ip_id, book_id),
    }, stats


def book_detail(ip_id: str, book_id: str) -> dict[str, Any]:
    detail, _ = _book_detail_with_stats(ip_id, book_id)
    return detail


def list_books(ip_id: str | None = None) -> list[dict[str, Any]]:
    if ip_id is not None:
        try:
            ip_id = validate_ip_id(ip_id)
        except PathSecurityError as exc:
            raise BookImportError(str(exc)) from exc
    root = _books_root()
    if not root.is_dir():
        return []
    if ip_id is not None:
        ip_dirs = [root / ip_id]
    else:
        ip_dirs = [p for p in root.iterdir() if p.is_dir()]
    books: list[dict[str, Any]] = []
    for ip_dir in ip_dirs:
        if not ip_dir.is_dir() or not _BOOK_ID_RE.match(ip_dir.name):
            continue
        for book_dir in ip_dir.iterdir():
            if not book_dir.is_dir() or not (book_dir / "book.json").is_file():
                continue
            try:
                detail, _ = _book_detail_with_stats(ip_dir.name, book_dir.name)
            except (FileNotFoundError, BookImportError):
                continue
            total = int(detail.get("chapter_count") or len(detail.get("chapters") or []))
            jobs_summary = detail.get("jobs") or {}
            books.append(
                {
                    "book_id": detail.get("book_id") or book_dir.name,
                    "ip_id": detail.get("ip_id") or ip_dir.name,
                    "title": detail.get("title") or "",
                    "source_filename": detail.get("source_filename") or "",
                    "source_format": detail.get("source_format") or "",
                    "chapter_count": total,
                    "created_at": detail.get("created_at") or "",
                    "rights": detail.get("rights") or {},
                    **_cover_fields(ip_dir.name, book_dir.name),
                    "jobs": {
                        "queued": int(jobs_summary.get("queued") or 0),
                        "running": int(jobs_summary.get("running") or 0),
                        "succeeded": int(jobs_summary.get("succeeded") or 0),
                        "failed": int(jobs_summary.get("failed") or 0),
                        "pending": int(jobs_summary.get("pending") or 0),
                        "total": total,
                    },
                }
            )
    books.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return books


def enqueue_book(
    *,
    ip_id: str,
    book_id: str,
    tts_provider: str | None = None,
    ambient: str | None = None,
    voice_id: str | None = None,
    reading_style: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    meta = load_book(ip_id, book_id)
    paths = [
        Path(ch["manuscript_path"])
        for ch in (meta.get("chapters") or [])
        if ch.get("manuscript_path")
    ]
    rights = meta.get("rights") or {}
    job_store.link_jobs_to_book(
        ip_id=ip_id,
        book_id=book_id,
        manuscript_paths=_manifest_paths(meta),
    )
    result = enqueue_batch(
        ip_id=ip_id,
        manuscript_paths=paths,
        tts_provider=tts_provider,
        ambient=ambient,
        voice_id=voice_id,
        reading_style=reading_style,
        force=force,
        default_rights_kind=rights.get("kind"),
        default_rights_source=rights.get("source"),
        book_id=book_id,
    )
    result["book_id"] = book_id
    # 队列满导致半截入队时，留下标记供巡检继续补；参数写入 meta 以便补队沿用
    queue_full = any(
        item.get("reason") == "queue_full" for item in (result.get("skipped") or [])
    )
    result["needs_refill"] = bool(queue_full)
    return result


def fill_incomplete_book(
    *,
    ip_id: str,
    book_id: str,
    tts_provider: str | None = None,
    ambient: str | None = None,
    voice_id: str | None = None,
    reading_style: str | None = None,
) -> dict[str, Any]:
    """补队从未入队的 pending 章（瞬时失败由 job_store.reopen_transient_failures 重开）。"""
    meta = load_book(ip_id, book_id)
    rights = meta.get("rights") or {}
    job_store.link_jobs_to_book(
        ip_id=ip_id,
        book_id=book_id,
        manuscript_paths=_manifest_paths(meta),
    )
    jobs = job_store.list_jobs(ip_id=ip_id, book_id=book_id, limit=2000)
    seen_paths: set[str] = set()
    for job in jobs:
        key = str(job.get("manuscript_path") or "")
        if key:
            seen_paths.add(key)

    paths: list[Path] = []
    for ch in meta.get("chapters") or []:
        raw = str(ch.get("manuscript_path") or "")
        if not raw:
            continue
        path = Path(raw)
        resolved = str(path.resolve()) if path.exists() else raw
        if raw in seen_paths or resolved in seen_paths:
            continue
        active = job_store.find_active_job(ip_id=ip_id, manuscript_path=raw)
        if active is None and resolved != raw:
            active = job_store.find_active_job(
                ip_id=ip_id, manuscript_path=resolved
            )
        if active is not None:
            continue
        try:
            _, existing = expected_audio_exists(
                ip_id=ip_id,
                manuscript_path=path,
                default_rights_kind=rights.get("kind"),
                default_rights_source=rights.get("source"),
            )
        except (OSError, ValueError, FileNotFoundError):
            existing = None
        if existing is not None:
            continue
        paths.append(path.resolve() if path.exists() else path)

    if not paths:
        return {
            "ok": True,
            "ip_id": ip_id,
            "book_id": book_id,
            "queued": [],
            "skipped": [],
            "queued_count": 0,
            "skipped_count": 0,
        }

    result = enqueue_batch(
        ip_id=ip_id,
        manuscript_paths=paths,
        tts_provider=tts_provider,
        ambient=ambient,
        voice_id=voice_id,
        reading_style=reading_style,
        force=False,
        default_rights_kind=rights.get("kind"),
        default_rights_source=rights.get("source"),
        book_id=book_id,
    )
    result["book_id"] = book_id
    return result


def fill_incomplete_books(*, limit_books: int = 20) -> int:
    """巡检：对仍有 pending 的书自动补队，返回新入队章数。"""
    total_queued = 0
    books = list_books()
    checked = 0
    for book in books:
        if checked >= max(1, limit_books):
            break
        jobs = book.get("jobs") or {}
        if int(jobs.get("pending") or 0) <= 0:
            continue
        checked += 1
        try:
            result = fill_incomplete_book(
                ip_id=str(book.get("ip_id") or ""),
                book_id=str(book.get("book_id") or ""),
            )
        except (BookImportError, FileNotFoundError, ValueError):
            continue
        total_queued += int(result.get("queued_count") or 0)
    return total_queued


def delete_book(ip_id: str, book_id: str) -> dict[str, Any]:
    """删除书籍目录、关联任务与仅属于该书的章节导出目录。"""
    meta = load_book(ip_id, book_id)
    try:
        safe_ip = validate_ip_id(ip_id)
    except PathSecurityError as exc:
        raise BookImportError(str(exc)) from exc
    book_dir = _book_dir(ip_id, book_id)
    job_store.link_jobs_to_book(
        ip_id=safe_ip,
        book_id=book_id,
        manuscript_paths=_manifest_paths(meta),
    )
    active, jobs = job_store.delete_jobs_for_book(safe_ip, book_id)
    if active:
        raise BookBusyError(
            f"《{meta.get('title') or book_id}》还有 {active} 个任务正在排队或合成，"
            "请等待完成后再删除"
        )

    export_root = (app_config.EXPORT_DIR / safe_ip).resolve()
    protected_exports: set[Path] = set()
    ip_root = _books_root() / safe_ip
    if ip_root.is_dir():
        for other in ip_root.iterdir():
            if other.name == book_id or not other.is_dir():
                continue
            other_meta_path = other / "book.json"
            if not other_meta_path.is_file():
                continue
            try:
                other_meta = json.loads(other_meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for ch in other_meta.get("chapters") or []:
                if isinstance(ch, dict) and ch.get("episode_id"):
                    protected_exports.add(
                        (app_config.EXPORT_DIR / safe_ip / str(ch["episode_id"])).resolve()
                    )

    candidate_exports: set[Path] = set()
    for ch in meta.get("chapters") or []:
        if isinstance(ch, dict) and ch.get("episode_id"):
            candidate_exports.add(
                (app_config.EXPORT_DIR / safe_ip / str(ch["episode_id"])).resolve()
            )
    for job in jobs:
        raw = str(job.get("export_dir") or "").strip()
        if raw:
            try:
                candidate_exports.add(Path(raw).resolve())
            except OSError:
                pass

    shutil.rmtree(book_dir, ignore_errors=False)

    removed_exports = 0
    for candidate in candidate_exports:
        if candidate == export_root or not candidate.is_relative_to(export_root):
            continue
        if candidate in protected_exports:
            continue
        if job_store.export_dir_in_use(safe_ip, str(candidate)):
            continue
        if candidate.is_dir():
            shutil.rmtree(candidate, ignore_errors=True)
            removed_exports += 1

    return {
        "ok": True,
        "deleted": True,
        "ip_id": safe_ip,
        "book_id": book_id,
        "title": meta.get("title") or book_id,
        "chapter_count": int(meta.get("chapter_count") or len(meta.get("chapters") or [])),
        "removed_jobs": len(jobs),
        "removed_export_dirs": removed_exports,
    }


def infer_book_id(*, ip_id: str, manuscript_path: str) -> str:
    """从文稿路径或历史任务推断所属书籍。"""
    try:
        ip_id = validate_ip_id(ip_id)
    except PathSecurityError as exc:
        raise BookImportError(str(exc)) from exc
    raw = str(manuscript_path or "")
    if not raw:
        return ""
    candidates = [raw]
    try:
        resolved = str(Path(raw).resolve())
    except OSError:
        resolved = raw
    if resolved not in candidates:
        candidates.append(resolved)
    books_root = _books_root()
    for candidate in candidates:
        try:
            rel = Path(candidate).resolve().relative_to(books_root.resolve() / ip_id)
        except (OSError, ValueError):
            continue
        parts = rel.parts
        if (
            len(parts) >= 2
            and _BOOK_ID_RE.match(parts[0])
            and (books_root / ip_id / parts[0] / "book.json").is_file()
        ):
            return parts[0]
    for candidate in candidates:
        found = job_store.latest_book_id(ip_id=ip_id, manuscript_path=candidate)
        if found:
            return found
    return ""


def recheck_and_retry_book(
    *,
    ip_id: str,
    book_id: str,
    tts_provider: str | None = None,
    ambient: str | None = None,
    voice_id: str | None = None,
    reading_style: str | None = None,
) -> dict[str, Any]:
    """重新核对书籍任务与音频，只把仍无音频的失败章节重新入队。"""
    meta = load_book(ip_id, book_id)
    detail, stats = _book_detail_with_stats(ip_id, book_id)
    failed_paths = [
        Path(str(ch["manuscript_path"]))
        for ch in detail.get("chapters") or []
        if ch.get("status") == "failed" and ch.get("manuscript_path")
    ]
    rights = meta.get("rights") or {}
    batch = enqueue_batch(
        ip_id=ip_id,
        manuscript_paths=failed_paths,
        tts_provider=tts_provider,
        ambient=ambient,
        voice_id=voice_id,
        reading_style=reading_style,
        force=False,
        default_rights_kind=rights.get("kind"),
        default_rights_source=rights.get("source"),
        book_id=book_id,
    )
    return {
        **batch,
        "ok": True,
        "book_id": book_id,
        "chapter_count": len(detail.get("chapters") or []),
        "failed_detected": len(failed_paths),
        "reconciled": stats,
    }
