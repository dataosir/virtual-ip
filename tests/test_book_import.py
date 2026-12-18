from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def _txt_book() -> bytes:
    return (
        "我的第一本书\n\n作者：测试\n\n"
        "这是一本关于夜雨与清晨的短篇故事集，收录了三则小故事。\n\n"
        "第一章 夜雨\n\n夜雨敲窗，巷口的灯忽明忽暗。\n\n第二段内容。\n\n"
        "第二章 清晨\n\n清晨的雾气还没散去。\n\n"
        "第三章 归途\n\n归途很长，但心里很安静。\n"
    ).encode("utf-8")


def _markdown_book() -> bytes:
    return (
        "# 书名\n\n简介文字。\n\n"
        "## 第一章 开始\n\n这是第一章正文。\n\n"
        "## 第二章 继续\n\n这是第二章正文。\n\n"
        "## 第三章 结束\n\n这是第三章正文。\n"
    ).encode("utf-8")


def _epub_book() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>测试之书</dc:title></metadata>"
            '<manifest>'
            '<item id="c1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c2" href="text/ch2.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            "<spine><itemref idref=\"c1\"/><itemref idref=\"c2\"/></spine>"
            "</package>",
        )
        zf.writestr(
            "OEBPS/text/ch1.xhtml",
            "<html><body><h1>第一章 出发</h1><p>出发的清晨很冷。</p></body></html>",
        )
        zf.writestr(
            "OEBPS/text/ch2.xhtml",
            "<html><body><h1>第二章 抵达</h1><p>抵达时天已经黑了。</p></body></html>",
        )
    return buf.getvalue()


def _epub_h2_with_wrapper_h1() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>结构测试</dc:title></metadata>"
            '<manifest>'
            '<item id="p0" href="p0.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="p1" href="p1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="p2" href="p2.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="p3" href="p3.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            '<spine><itemref idref="p0"/><itemref idref="p1"/>'
            '<itemref idref="p2"/><itemref idref="p3"/></spine>'
            "</package>",
        )
        zf.writestr("p0.xhtml", "<html><body><h1>扉页</h1><p>扉页内容。</p></body></html>")
        zf.writestr(
            "p1.xhtml",
            "<html><body><h2>第一章</h2><h3>1</h3><p>第一章正文。</p></body></html>",
        )
        zf.writestr(
            "p2.xhtml",
            "<html><body><h2>第二章</h2><h3>1</h3><p>第二章正文。</p></body></html>",
        )
        zf.writestr("p3.xhtml", "<html><body><h1>版权页</h1><p>版权信息。</p></body></html>")
    return buf.getvalue()


def _docx_book() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>"
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
            "<w:r><w:t>第一章 起点</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>起点正文内容。</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
            "<w:r><w:t>第二章 终点</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>终点正文内容。</w:t></w:r></w:p>"
            "</w:body></w:document>",
        )
    return buf.getvalue()


def test_split_txt_book_chapters_and_preface():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("我的书.txt", _txt_book())
    assert parsed.source_format == "txt"
    assert [ch.title for ch in parsed.chapters] == [
        "前言",
        "第一章 夜雨",
        "第二章 清晨",
        "第三章 归途",
    ]
    assert "夜雨敲窗" in parsed.chapters[1].body


def test_split_txt_without_headings_is_single_chapter():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("散文.txt", "只有一段话，没有章节标题。".encode("utf-8"))
    assert len(parsed.chapters) == 1
    assert parsed.chapters[0].title == "散文"


def test_split_markdown_uses_repeated_heading_level():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("书.md", _markdown_book())
    titles = [ch.title for ch in parsed.chapters]
    assert titles == ["第一章 开始", "第二章 继续", "第三章 结束"]
    assert "第一章正文" in parsed.chapters[0].body


def test_split_epub_spine_documents():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("test.epub", _epub_book())
    assert parsed.title == "测试之书"
    assert [ch.title for ch in parsed.chapters] == ["第一章 出发", "第二章 抵达"]
    assert "出发的清晨" in parsed.chapters[0].body


def test_split_epub_h2_chapters_with_h1_wrapper_docs():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("test.epub", _epub_h2_with_wrapper_h1())
    assert [ch.title for ch in parsed.chapters] == [
        "扉页",
        "第一章",
        "第二章",
        "版权页",
    ]
    assert "第一章正文" in parsed.chapters[1].body
    assert "第二章正文" in parsed.chapters[2].body


def test_split_skips_toc_chapter_in_markdown():
    from app.services.book_import import split_book_bytes

    md = (
        "# 书名\n\n"
        "## 目录\n\n第一章 开始……\n\n第二章 继续……\n\n"
        "## 第一章 开始\n\n第一章正文内容。\n\n"
        "## 第二章 继续\n\n第二章正文内容。\n"
    ).encode("utf-8")
    parsed = split_book_bytes("书.md", md)
    assert [ch.title for ch in parsed.chapters] == ["第一章 开始", "第二章 继续"]


def test_split_docx_headings():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("test.docx", _docx_book())
    assert [ch.title for ch in parsed.chapters] == ["第一章 起点", "第二章 终点"]


def test_split_rejects_bad_format_and_empty():
    from app.services.book_import import BookImportError, split_book_bytes

    with pytest.raises(BookImportError):
        split_book_bytes("book.pdf", b"%PDF")
    with pytest.raises(BookImportError):
        split_book_bytes("book.txt", b"")


def test_save_book_writes_front_matter_and_validates_rights(tmp_path, monkeypatch):
    from app.services.book_import import BookImportError, load_book, save_book

    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    with pytest.raises(BookImportError):
        save_book(
            _txt_book(),
            "book.txt",
            ip_id="demo-reader",
            rights_kind="unauthorized",
        )

    meta = save_book(
        _txt_book(),
        "夜雨集.txt",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    assert meta["chapter_count"] == 4
    first = Path(meta["chapters"][0]["manuscript_path"])
    assert first.is_file()
    text = first.read_text(encoding="utf-8")
    assert "kind: public_domain" in text
    assert meta["book_id"] in text
    loaded = load_book("demo-reader", meta["book_id"])
    assert loaded["title"] == "夜雨集"
    assert loaded["chapters"][1]["title"] == "第一章 夜雨"


def test_imported_chapter_can_be_produced(tmp_path, monkeypatch):
    from app.services.book_import import save_book
    from app.services.pipeline import produce_episode

    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    export_root = tmp_path / "exports"
    monkeypatch.setattr("app.services.pipeline.EXPORT_DIR", export_root)

    meta = save_book(
        _markdown_book(),
        "书.md",
        ip_id="demo-reader",
        rights_kind="original",
        rights_source="自撰",
    )
    chapter = Path(meta["chapters"][0]["manuscript_path"])
    package = produce_episode(
        ip_id="demo-reader",
        manuscript_path=chapter,
        export_root=export_root,
        tts_provider="mock",
    )
    assert package.audio_path.is_file()
    assert package.episode_id.startswith("ch001-")


def test_api_book_import_enqueue_detail_and_zip(tmp_path, monkeypatch):
    import app.main as main_mod
    from app.store import episode_store, job_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)

    with TestClient(main_mod.app) as client:
        preview = client.post(
            "/api/books/split-preview",
            files={"file": ("书.md", _markdown_book(), "text/markdown")},
        )
        assert preview.status_code == 200, preview.text
        preview_body = preview.json()
        assert preview_body["chapter_count"] == 3
        assert preview_body["quality_issue_count"] == 3
        assert preview_body["quality_blocked"] is False
        assert all(
            issue["code"] == "too_short"
            for issue in preview_body["quality_issues"]
        )

        bad_rights = client.post(
            "/api/books/import",
            data={"ip_id": "demo-reader", "rights_kind": "unauthorized"},
            files={"file": ("书.md", _markdown_book(), "text/markdown")},
        )
        assert bad_rights.status_code == 400

        res = client.post(
            "/api/books/import",
            data={
                "ip_id": "demo-reader",
                "rights_kind": "original",
                "rights_source": "自撰",
                "enqueue": "true",
                "tts_provider": "mock",
            },
            files={"file": ("书.md", _markdown_book(), "text/markdown")},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        book_id = body["book_id"]
        assert body["chapter_count"] == 3
        assert body["quality_issue_count"] == 3
        assert body["quality_blocked"] is False
        assert body["queued_count"] == 3
        assert body["jobs"]["queued"] == 3
        assert len(body["chapters"]) == 3
        assert body["chapters"][0]["status"] == "queued"

        detail = client.get(f"/api/books/demo-reader/{book_id}")
        assert detail.status_code == 200
        assert detail.json()["jobs"]["queued"] == 3

        listed = client.get("/api/books?ip_id=demo-reader").json()
        assert any(b["book_id"] == book_id for b in listed["books"])

        again = client.post(
            f"/api/books/demo-reader/{book_id}/enqueue",
            json={"tts_provider": "mock"},
        )
        assert again.status_code == 200, again.text
        assert again.json()["queued_count"] == 0
        assert again.json()["skipped_count"] == 3

        jobs = client.get(f"/api/jobs?book_id={book_id}").json()["jobs"]
        assert len(jobs) == 3
        # 模拟一章已产出，导出 zip 能取走音频
        fake_audio = tmp_path / "ch001-audio.mp3"
        fake_audio.write_bytes(b"ID3fake-audio")
        job_store.mark_succeeded(
            jobs[0]["job_id"],
            episode_id="ch001-第一章-开始",
            title="第一章 开始",
            audio_path=str(fake_audio),
            export_dir=str(tmp_path),
            upload_guide_path="",
        )
        exported = client.get(f"/api/books/demo-reader/{book_id}/export.zip")
        assert exported.status_code == 200
        with zipfile.ZipFile(io.BytesIO(exported.content)) as zf:
            names = set(zf.namelist())
        assert "ch001-audio.mp3" in names
        assert "book.json" in names


def test_api_upload_accepts_epub_and_md(tmp_path, monkeypatch):
    import app.main as main_mod
    from app.store import episode_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)

    with TestClient(main_mod.app) as client:
        missing_rights = client.post(
            "/api/uploads",
            data={"ip_id": "demo-reader", "enqueue": "false"},
            files={"files": ("book.epub", _epub_book(), "application/epub+zip")},
        )
        assert missing_rights.status_code == 400

        res = client.post(
            "/api/uploads",
            data={
                "ip_id": "demo-reader",
                "default_rights_kind": "public_domain",
                "default_rights_source": "公版",
                "enqueue": "true",
                "tts_provider": "mock",
            },
            files={"files": ("book.epub", _epub_book(), "application/epub+zip")},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True
        epub_saved = body["saved"][0]
        assert epub_saved["format"] == "epub"
        assert epub_saved["chapter_count"] == 2
        assert epub_saved["queued_count"] == 2
        jobs = client.get(f"/api/jobs?book_id={epub_saved['book_id']}").json()["jobs"]
        assert len(jobs) == 2

        md_res = client.post(
            "/api/uploads",
            data={
                "ip_id": "demo-reader",
                "default_rights_kind": "original",
                "enqueue": "false",
            },
            files={"files": ("notes.md", "# 标题\n\n正文。".encode(), "text/markdown")},
        )
        assert md_res.status_code == 200, md_res.text
        assert md_res.json()["saved"][0]["filename"] == "notes.md"


def test_epub_with_simple_doctype_allowed_and_entity_rejected():
    import pytest
    from app.services.book_import import BookImportError, split_book_bytes

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<!DOCTYPE container PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
            '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<!DOCTYPE package PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
            '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>兼容旧版书</dc:title></metadata>"
            '<manifest><item id="c1" href="text/ch1.xhtml" '
            'media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/text/ch1.xhtml",
            "<html><body><h1>第一章 开始</h1><p>这是正文。</p></body></html>",
        )
    parsed = split_book_bytes("old.epub", buf.getvalue())
    assert parsed.title == "兼容旧版书"
    assert len(parsed.chapters) == 1

    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><container/>',
        )
        zf.writestr('OEBPS/content.opf', '<package/>')
    with pytest.raises(BookImportError):
        split_book_bytes("evil.epub", evil.getvalue())


def test_epub_internal_doctype_without_entity_reference():
    import pytest
    from app.services.book_import import BookImportError, split_book_bytes

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<!DOCTYPE package [<!ENTITY foo "bar">]>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>内部子集书</dc:title></metadata>"
            '<manifest><item id="c1" href="text/ch1.xhtml" '
            'media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/text/ch1.xhtml",
            "<html><body><h1>第一章</h1><p>正文。</p></body></html>",
        )
    parsed = split_book_bytes("internal.epub", buf.getvalue())
    assert parsed.title == "内部子集书"

    # 引用未定义实体（原本来自被剥离的 DTD）必须解析失败，不能展开外部实体
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<!DOCTYPE container [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="&xxe;"/></rootfiles></container>',
        )
        zf.writestr("OEBPS/content.opf", "<package/>")
    with pytest.raises(BookImportError):
        split_book_bytes("xxe.epub", bad.getvalue())


def _epub_toc_book() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>测试之书</dc:title></metadata>"
            '<manifest>'
            '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
            '<item id="c1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c2" href="text/ch2.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="toc" href="text/toc.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            "<spine toc=\"ncx\"><itemref idref=\"c1\"/><itemref idref=\"c2\"/>"
            '<itemref idref="toc"/></spine>'
            "</package>",
        )
        zf.writestr(
            "OEBPS/toc.ncx",
            '<?xml version="1.0"?>'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            "<navMap>"
            '<navPoint id="n1"><navLabel><text>第一章 出发</text></navLabel>'
            '<content src="text/ch1.xhtml"/></navPoint>'
            '<navPoint id="n2"><navLabel><text>第二章 抵达</text></navLabel>'
            '<content src="text/ch2.xhtml"/></navPoint>'
            "</navMap></ncx>",
        )
        for name, heading, body in (
            ("OEBPS/text/ch1.xhtml", "第一章 出发", "出发的清晨很冷。"),
            ("OEBPS/text/ch2.xhtml", "第二章 抵达", "抵达时天已经黑了。"),
        ):
            zf.writestr(
                name,
                "<html><head><title>测试之书</title></head><body>"
                f'<p><span class="bold">{heading}</span></p>'
                f"<p>{body}</p></body></html>",
            )
        zf.writestr(
            "OEBPS/text/toc.xhtml",
            "<html><head><title>测试之书</title></head><body>"
            "<p><span>目录</span></p>"
            '<p><a href="Xiao_Gou_Qian_Qian_split_001.html#p1">第一章 出发</a></p>'
            '<p><a href="Xiao_Gou_Qian_Qian_split_002.html#p2">第二章 抵达</a></p>'
            "</body></html>",
        )
    return buf.getvalue()


def test_split_epub_uses_toc_titles_and_skips_toc_page():
    from app.services.book_import import split_book_bytes

    parsed = split_book_bytes("test.epub", _epub_toc_book())
    assert parsed.title == "测试之书"
    assert [ch.title for ch in parsed.chapters] == ["第一章 出发", "第二章 抵达"]
    assert parsed.chapters[0].body == "出发的清晨很冷。"
    assert parsed.chapters[1].body == "抵达时天已经黑了。"


def _epub_with_embedded_cover() -> tuple[bytes, bytes]:
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2n1cAAAAASUVORK5CYII="
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>有封面的书</dc:title><dc:creator>测试作者</dc:creator>"
            '<meta name="cover" content="cover-img"/>'
            "</metadata>"
            '<manifest>'
            '<item id="cover-img" href="images/cover.png" media-type="image/png"/>'
            '<item id="c1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            '<spine><itemref idref="c1"/></spine>'
            "</package>",
        )
        zf.writestr("OEBPS/images/cover.png", png)
        zf.writestr(
            "OEBPS/text/ch1.xhtml",
            "<html><body><h1>第一章 开始</h1><p>正文内容。</p></body></html>",
        )
    return buf.getvalue(), png


def test_import_uses_epub_cover_and_author(tmp_path, monkeypatch):
    from app.services.book_import import load_book, save_book

    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    epub, png = _epub_with_embedded_cover()
    meta = save_book(
        epub,
        "有封面.epub",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    book_dir = Path(meta["book_dir"])
    assert (book_dir / "cover.png").read_bytes() == png
    assert not (book_dir / "cover.jpg").exists()
    loaded = load_book("demo-reader", meta["book_id"])
    assert loaded["author"] == "测试作者"
    assert loaded["chapter_count"] == 1


def test_import_generates_template_cover_when_missing(tmp_path, monkeypatch):
    from app.services.book_import import save_book

    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    meta = save_book(
        "# 夜雨集\n\n## 第一章 夜雨\n\n夜雨敲窗。\n".encode(),
        "夜雨集.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    book_dir = Path(meta["book_dir"])
    cover = book_dir / "cover.jpg"
    assert cover.is_file()
    data = cover.read_bytes()
    assert data.startswith(b"\xff\xd8\xff")
    from PIL import Image

    with Image.open(cover) as img:
        assert img.size == (1200, 1600)


def test_validate_book_chapters_flags_suspicious_structure():
    from app.services.book_import import BookChapter, validate_book_chapters

    chapters = [
        BookChapter("序言", "甲" * 500),
        BookChapter("序言", "乙" * 500),
        BookChapter("第15章", "丙" * 500),
        BookChapter("第一章 开始", "丁" * 500),
        BookChapter("第二章 继续", "戊" * 20001),
        BookChapter("第三章 结束", "短"),
    ]
    issues = validate_book_chapters(chapters)
    codes = {(issue["index"], issue["code"]) for issue in issues}
    assert (2, "duplicate_title") in codes
    assert (3, "numbering_inconsistent") in codes
    assert (5, "too_long") in codes
    assert (6, "too_short") in codes
    assert all(issue["message"] for issue in issues)
    assert all(issue["severity"] in {"warning", "high"} for issue in issues)


def test_validate_book_chapters_flags_single_long_chapter():
    from app.services.book_import import BookChapter, validate_book_chapters

    issues = validate_book_chapters([BookChapter("整本", "长" * 20001)])
    codes = {issue["code"] for issue in issues}
    assert "single_chapter" in codes


def _duplicate_title_markdown_book() -> bytes:
    body = "甲" * 200
    return (
        f"# 风险书\n\n## 序言\n\n{body}\n\n"
        f"## 序言\n\n{body}\n\n## 第一章 开始\n\n{body}\n"
    ).encode()


def _epub_duplicate_title_book() -> bytes:
    body = "重复正文。" * 40
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>重复标题之书</dc:title></metadata>"
            '<manifest>'
            '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            '<spine><itemref idref="c1"/><itemref idref="c2"/></spine>'
            "</package>",
        )
        zf.writestr(
            "c1.xhtml",
            f"<html><body><h1>重复标题</h1><p>{body}</p></body></html>",
        )
        zf.writestr(
            "c2.xhtml",
            f"<html><body><h1>重复标题</h1><p>{body}</p></body></html>",
        )
    return buf.getvalue()


def test_import_blocks_auto_enqueue_on_high_quality_issues(tmp_path, monkeypatch):
    import app.main as main_mod
    from app.services import book_import
    from app.store import episode_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)

    with TestClient(main_mod.app) as client:
        res = client.post(
            "/api/books/import",
            data={
                "ip_id": "demo-reader",
                "rights_kind": "original",
                "rights_source": "自撰",
                "enqueue": "true",
                "tts_provider": "mock",
            },
            files={
                "file": (
                    "风险书.md",
                    _duplicate_title_markdown_book(),
                    "text/markdown",
                )
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        book_id = body["book_id"]
        assert body["quality_blocked"] is True
        assert body["enqueue_skipped"] == "quality_blocked"
        assert body["queued_count"] == 0
        assert body["jobs"]["queued"] == 0
        assert any(
            issue["code"] == "duplicate_title"
            for issue in body["quality_issues"]
        )

        fill = book_import.fill_incomplete_book(
            ip_id="demo-reader", book_id=book_id
        )
        assert fill.get("blocked_by_quality") is True
        assert fill["queued_count"] == 0

        again = client.post(
            f"/api/books/demo-reader/{book_id}/enqueue",
            json={"tts_provider": "mock"},
        )
        assert again.status_code == 200, again.text
        assert again.json()["queued_count"] == 3
        detail = client.get(f"/api/books/demo-reader/{book_id}").json()
        assert detail["quality_blocked"] is False
        assert detail["quality_issue_count"] >= 1


def test_upload_epub_with_quality_issues_skips_auto_enqueue(tmp_path, monkeypatch):
    import app.main as main_mod
    from app.store import episode_store

    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)

    with TestClient(main_mod.app) as client:
        res = client.post(
            "/api/uploads",
            data={
                "ip_id": "demo-reader",
                "default_rights_kind": "public_domain",
                "default_rights_source": "公版",
                "enqueue": "true",
                "tts_provider": "mock",
            },
            files={
                "files": (
                    "risk.epub",
                    _epub_duplicate_title_book(),
                    "application/epub+zip",
                )
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        saved = body["saved"][0]
        assert saved["quality_blocked"] is True
        assert saved["queued_count"] == 0
        assert saved["enqueue_skipped"] == "quality_blocked"
        assert any(
            issue["code"] == "duplicate_title"
            for issue in saved["quality_issues"]
        )
        assert "暂缓自动入队" in body["message"]
        jobs = client.get(f"/api/jobs?book_id={saved['book_id']}").json()["jobs"]
        assert jobs == []
