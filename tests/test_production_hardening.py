from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import auth
from app.services import usage
from app.store import episode_store, job_store


def _client(monkeypatch: pytest.MonkeyPatch, **attrs) -> TestClient:
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "start_worker", lambda: None)
    monkeypatch.setattr(main_mod, "stop_worker", lambda **kw: None)
    for key, value in attrs.items():
        monkeypatch.setattr(main_mod, key, value)
    return TestClient(main_mod.app)


def test_production_security_config_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "APP_ENV", "production")
    monkeypatch.setattr(config, "API_AUTH_TOKEN", "short")
    monkeypatch.setattr(config, "API_ADMIN_TOKEN", "")
    monkeypatch.setattr(config, "API_AUTH_REQUIRED", False)
    monkeypatch.setattr(config, "API_AUTH_COOKIE_SECURE", False)
    monkeypatch.setattr(config, "ENABLE_DOCS", True)
    with pytest.raises(RuntimeError):
        auth.validate_security_config()

    monkeypatch.setattr(config, "API_AUTH_TOKEN", "a" * 32)
    monkeypatch.setattr(config, "API_ADMIN_TOKEN", "b" * 32)
    monkeypatch.setattr(config, "API_AUTH_REQUIRED", True)
    monkeypatch.setattr(config, "API_AUTH_COOKIE_SECURE", True)
    monkeypatch.setattr(config, "ENABLE_DOCS", False)
    auth.validate_security_config()


def test_admin_token_role_separation_and_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "API_AUTH_TOKEN", "operator-token-123")
    monkeypatch.setattr(config, "API_ADMIN_TOKEN", "admin-token-456789")
    monkeypatch.setattr(config, "API_AUTH_REQUIRED", False)
    monkeypatch.setattr(config, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(config, "RATE_LIMIT_GENERAL_PER_MINUTE", 2)
    monkeypatch.setattr(config, "RATE_LIMIT_EXPENSIVE_PER_MINUTE", 2)
    with _client(monkeypatch) as client:
        op = client.post(
            "/api/qwen/voices/design",
            headers={"X-API-Key": "operator-token-123"},
            json={"voice_prompt": "test"},
        )
        assert op.status_code == 403
        admin = client.post(
            "/api/qwen/voices/design",
            headers={"X-API-Key": "admin-token-456789"},
            json={"voice_prompt": "test"},
        )
        assert admin.status_code != 403
        # 限流按凭证分桶：operator 的失败请求不消耗 admin 额度；admin 第 3 次请求触发 429
        ok = client.get("/api/ips", headers={"X-API-Key": "admin-token-456789"})
        assert ok.status_code == 200
        limited = client.get(
            "/api/ips", headers={"X-API-Key": "admin-token-456789"}
        )
        assert limited.status_code == 429
        assert limited.headers.get("Retry-After")


def test_request_body_hard_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr("app.config.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "MAX_REQUEST_BODY_BYTES", 128)
    with _client(monkeypatch, UPLOAD_DIR=tmp_path / "uploads") as client:
        res = client.post(
            "/api/compose",
            content='{"ip_id":"demo-reader","text":"' + "很长的文本" * 40 + '"}',
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 413
        assert res.json()["trace_id"] == res.headers["X-Trace-Id"]


def test_queue_limit_and_daily_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(episode_store, "DB_PATH", tmp_path / "episodes.db")
    monkeypatch.setattr(config, "JOB_QUEUE_MAX_ACTIVE", 1)
    monkeypatch.setattr(config, "JOB_QUEUE_MAX_ACTIVE_PER_IP", 10)
    job_store.create_job(
        ip_id="demo-reader",
        manuscript_path=str(tmp_path / "a.md"),
    )
    with pytest.raises(job_store.QueueLimitError):
        job_store.create_job(
            ip_id="demo-reader",
            manuscript_path=str(tmp_path / "b.md"),
        )

    monkeypatch.setattr(
        config, "TTS_DAILY_CHAR_LIMITS", {"edge": 100, "mock": 0}
    )
    usage.consume_budget("edge", 60)
    with pytest.raises(usage.BudgetExceededError):
        usage.consume_budget("edge", 50)
    assert usage.daily_usage("edge") == {"edge": 60}
