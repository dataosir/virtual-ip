from __future__ import annotations

import io
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app import auth as auth_mod
from app import config
from app.security import (
    PathSecurityError,
    resolve_path_within,
    validate_episode_id,
)
from app.services import book_import
from app.services.book_import import BookImportError, list_books, save_book
from app.services.ip_loader import load_ip
from app.services.manuscript_loader import load_manuscript
from app.services.tts_providers import provider_status
from app.store import episode_store


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr(config, "API_AUTH_TOKEN", "")
    monkeypatch.setattr(config, "API_AUTH_REQUIRED", False)
    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    auth_mod.reset_login_throttle()
    yield
    auth_mod.reset_login_throttle()


def _client() -> TestClient:
    return TestClient(main_mod.app)


def test_path_traversal_blocked_on_endpoints():
    with _client() as client:
        for raw in (
            "../../etc/passwd",
            "/etc/passwd",
            "sample-content/../app/config.py",
        ):
            res = client.post(
                "/api/produce",
                json={
                    "ip_id": "demo-reader",
                    "manuscript_path": raw,
                    "tts_provider": "mock",
                },
            )
            assert res.status_code == 400, (raw, res.text)

            res = client.post("/api/rights/check", json={"manuscript_path": raw})
            assert res.status_code == 400, (raw, res.text)

            res = client.post(
                "/api/jobs/produce",
                json={
                    "ip_id": "demo-reader",
                    "manuscript_path": raw,
                    "tts_provider": "mock",
                },
            )
            assert res.status_code == 400, (raw, res.text)


def test_symlink_escape_rejected(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.md"
    secret.write_text("# secret\n", encoding="utf-8")
    link = root / "link.md"
    link.symlink_to(secret)
    with pytest.raises(PathSecurityError):
        resolve_path_within(str(link), [root], base_dir=tmp_path)
    assert resolve_path_within(
        str(root / "ok.md"), [root], base_dir=tmp_path
    ) == (root / "ok.md").resolve()


def test_invalid_ids_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError):
        validate_episode_id("../evil")
    bad = tmp_path / "bad.md"
    bad.write_text("---\nepisode_id: ../evil\ntitle: x\n---\n\n正文\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_manuscript(bad)

    with pytest.raises(ValueError):
        load_ip("../demo-reader")
    with pytest.raises(BookImportError):
        save_book(
            b"# t\n\nbody",
            "t.md",
            ip_id="../evil",
            rights_kind="original",
        )
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    with pytest.raises(BookImportError):
        list_books(ip_id="../evil")

    with _client() as client:
        res = client.get("/api/books", params={"ip_id": "../evil"})
        assert res.status_code == 400


def test_upload_file_count_and_size_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    upload_root = tmp_path / "uploads"
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", upload_root)
    monkeypatch.setattr(config, "UPLOAD_DIR", upload_root)
    monkeypatch.setattr(main_mod, "MAX_BOOK_BYTES", 16)
    monkeypatch.setattr(main_mod, "MAX_UPLOAD_FILES", 1)
    monkeypatch.setattr(main_mod, "MAX_UPLOAD_TOTAL_BYTES", 24)

    with _client() as client:
        too_many = client.post(
            "/api/uploads",
            data={"ip_id": "demo-reader", "enqueue": "false"},
            files=[
                ("files", ("a.md", b"hello", "text/markdown")),
                ("files", ("b.md", b"world", "text/markdown")),
            ],
        )
        assert too_many.status_code == 400
        assert "最多上传" in too_many.json()["detail"]

        monkeypatch.setattr(main_mod, "MAX_UPLOAD_FILES", 5)
        too_big = client.post(
            "/api/uploads",
            data={"ip_id": "demo-reader", "enqueue": "false"},
            files=[("files", ("big.md", b"x" * 32, "text/markdown"))],
        )
        assert too_big.status_code == 400

        monkeypatch.setattr(main_mod, "MAX_UPLOAD_TOTAL_BYTES", 12)
        total_too_big = client.post(
            "/api/uploads",
            data={"ip_id": "demo-reader", "enqueue": "false"},
            files=[
                ("files", ("a.md", b"a" * 10, "text/markdown")),
                ("files", ("b.md", b"b" * 10, "text/markdown")),
            ],
        )
        assert total_too_big.status_code == 400
        assert "总大小" in total_too_big.json()["detail"]

        monkeypatch.setattr(main_mod, "MAX_BOOK_BYTES", 8)
        preview = client.post(
            "/api/books/split-preview",
            files={"file": ("big.md", b"0123456789abcdef", "text/markdown")},
        )
        assert preview.status_code == 400


def _docx_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_zip_bomb_limits(monkeypatch: pytest.MonkeyPatch):
    xml = (
        b'<?xml version="1.0"?><w:document '
        b'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body><w:p><w:r><w:t>hello</w:t></w:r></w:p></w:body></w:document>"
    )
    data = _docx_zip({"word/document.xml": xml, "extra.txt": b"x"})

    monkeypatch.setattr(book_import, "_MAX_ZIP_ENTRIES", 1)
    with pytest.raises(BookImportError) as excinfo:
        book_import.split_book_bytes("book.docx", data)
    assert "条目过多" in str(excinfo.value)
    monkeypatch.undo()

    monkeypatch.setattr(book_import, "_MAX_ZIP_TOTAL_BYTES", 20)
    with pytest.raises(BookImportError) as excinfo:
        book_import.split_book_bytes(
            "book.docx", _docx_zip({"word/document.xml": xml + b" " * 64})
        )
    assert "总体积过大" in str(excinfo.value)
    monkeypatch.undo()

    monkeypatch.setattr(book_import, "_MAX_ZIP_RATIO", 2)
    with pytest.raises(BookImportError) as excinfo:
        book_import.split_book_bytes(
            "book.docx",
            _docx_zip({"word/document.xml": xml + b"A" * (1024 * 1024 + 10)}),
        )
    assert "压缩比异常" in str(excinfo.value)


def test_health_does_not_leak_paths_or_probe(monkeypatch: pytest.MonkeyPatch):
    from app.services.tts_providers import cosyvoice

    def boom(*args, **kwargs):
        raise AssertionError("health 不应触发远程探活")

    monkeypatch.setattr(cosyvoice, "probe_reachable", boom)
    status = provider_status()
    assert "base_url" not in status["qwen"]
    assert "ref_wav" not in status["cosyvoice"]
    assert "reachable" not in status["cosyvoice"]

    with _client() as client:
        body = client.get("/api/health").json()
        assert "cosyvoice" in body["tts_providers"]
        assert "base_url" not in body["tts"]["qwen"]
        assert "ref_wav" not in body["tts"]["cosyvoice"]
        assert "reachable" not in body["tts"]["cosyvoice"]


def test_auth_gate_headers_cookie_csrf_and_health(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "API_AUTH_TOKEN", "test-secret-token")
    monkeypatch.setattr(config, "API_AUTH_REQUIRED", False)

    with _client() as client:
        unauth = client.get("/api/ips")
        assert unauth.status_code == 401
        data = unauth.json()
        assert data["detail"]
        assert data["trace_id"]
        assert unauth.headers["X-Trace-Id"] == data["trace_id"]
        assert unauth.headers["X-Content-Type-Options"] == "nosniff"
        assert unauth.headers["X-Frame-Options"] == "DENY"
        assert "default-src 'self'" in unauth.headers["Content-Security-Policy"]

        status = client.get("/api/auth/status").json()
        assert status == {
            "auth_required": True,
            "authenticated": False,
            "login_configured": True,
        }

        public_health = client.get("/api/health")
        assert public_health.status_code == 200
        public = public_health.json()
        assert public["status"] == "ok"
        assert public["version"]
        assert public["voices"] == []
        assert public["tts"] == {}

        by_key = client.get("/api/ips", headers={"X-API-Key": "test-secret-token"})
        assert by_key.status_code == 200
        by_bearer = client.get(
            "/api/ips", headers={"Authorization": "Bearer test-secret-token"}
        )
        assert by_bearer.status_code == 200

        full_health = client.get(
            "/api/health", headers={"X-API-Key": "test-secret-token"}
        ).json()
        assert full_health["voices"]
        assert "base_url" not in full_health["tts"]["qwen"]

        bad_login = client.post("/api/auth/login", json={"token": "wrong"})
        assert bad_login.status_code == 401

        ok_login = client.post("/api/auth/login", json={"token": "test-secret-token"})
        assert ok_login.status_code == 200
        assert ok_login.json()["authenticated"] is True
        assert config.API_AUTH_COOKIE_NAME in client.cookies

        assert client.get("/api/ips").status_code == 200

        csrf = client.post(
            "/api/rights/check",
            headers={"Origin": "https://evil.example"},
            json={"manuscript_path": "sample-content/ep01-gongban-duanwen.md"},
        )
        assert csrf.status_code == 403

        same_origin = client.post(
            "/api/rights/check",
            headers={"Origin": "http://testserver"},
            json={"manuscript_path": "sample-content/ep01-gongban-duanwen.md"},
        )
        assert same_origin.status_code == 200

        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert logout.json()["authenticated"] is False
        assert client.get("/api/ips").status_code == 401


def test_auth_required_without_token_fails_closed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "API_AUTH_TOKEN", "")
    monkeypatch.setattr(config, "API_AUTH_REQUIRED", True)
    with _client() as client:
        res = client.get("/api/ips")
        assert res.status_code == 503
        assert "未配置访问令牌" in res.json()["detail"]
        assert client.get("/api/health").status_code == 200
        assert client.post("/api/auth/login", json={"token": "x"}).status_code == 503


def test_auth_disabled_by_default():
    with _client() as client:
        assert client.get("/api/ips").status_code == 200
        status = client.get("/api/auth/status").json()
        assert status["auth_required"] is False
        assert status["authenticated"] is True


def test_login_throttle(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "API_AUTH_TOKEN", "secret")
    monkeypatch.setattr(auth_mod, "_LOGIN_MAX_ATTEMPTS", 2)
    with _client() as client:
        assert client.post("/api/auth/login", json={"token": "a"}).status_code == 401
        assert client.post("/api/auth/login", json={"token": "b"}).status_code == 401
        blocked = client.post("/api/auth/login", json={"token": "secret"})
        assert blocked.status_code == 429


def test_bundle_zip_named_after_book(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from starlette.testclient import TestClient as StarletteClient

    from app.services.book_import import save_book as save_book_fn
    from app.services.pipeline import produce_episode
    from app.store import job_store

    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", tmp_path / "uploads")
    export_root = tmp_path / "exports"
    monkeypatch.setattr("app.services.pipeline.EXPORT_DIR", export_root)

    md = (
        "# 夜雨集\n\n## 第一章 夜雨\n\n夜雨敲窗，巷口的灯忽明忽暗。\n\n"
        "## 第二章 清晨\n\n清晨的雾气还没散去。\n"
    ).encode()
    meta = save_book_fn(
        md,
        "夜雨集.md",
        ip_id="demo-reader",
        rights_kind="public_domain",
        rights_source="公版",
    )
    for chapter in meta["chapters"]:
        manuscript = Path(chapter["manuscript_path"])
        package = produce_episode(
            ip_id="demo-reader",
            manuscript_path=manuscript,
            export_root=export_root,
            tts_provider="mock",
        )
        job = job_store.create_job(
            ip_id="demo-reader",
            manuscript_path=str(manuscript),
            book_id=meta["book_id"],
        )
        job_store.mark_succeeded(
            job["id"],
            episode_id=package.episode_id,
            title=package.title,
            audio_path=str(package.audio_path),
            export_dir=str(package.export_dir),
            upload_guide_path=str(package.upload_guide_path),
        )

    async def _noop_start():
        return None

    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    with StarletteClient(main_mod.app) as client:
        res = client.get("/api/audio/export.zip", params={"ip_id": "demo-reader"})
        assert res.status_code == 200, res.text
        disposition = res.headers["content-disposition"]
        assert "filename*=utf-8''" in disposition.lower()
        encoded = disposition.split("''", 1)[1].split(";")[0]
        assert unquote(encoded) == "夜雨集.zip"

        book_res = client.get(
            "/api/audio/export.zip",
            params={"ip_id": "demo-reader", "book_id": meta["book_id"]},
        )
        assert book_res.status_code == 200
        book_disp = book_res.headers["content-disposition"]
        book_encoded = book_disp.split("''", 1)[1].split(";")[0]
        assert unquote(book_encoded) == "夜雨集.zip"

        merged = client.get(
            "/api/audio/merged.mp3",
            params={"ip_id": "demo-reader", "book_id": meta["book_id"]},
        )
        assert merged.status_code == 200
        merged_disp = merged.headers["content-disposition"]
        merged_encoded = merged_disp.split("''", 1)[1].split(";")[0]
        assert unquote(merged_encoded) == "夜雨集.mp3"
