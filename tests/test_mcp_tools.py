"""MCP tool 逻辑测试（不依赖 mcp 包）。"""

from pathlib import Path

import pytest

from app.mcp.tools import execute_vip_tool
from app.services.pipeline import produce_episode
from app.store import episode_store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def produced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "episodes.db"
    monkeypatch.setattr(episode_store, "DB_PATH", db)
    package = produce_episode(
        ip_id="demo-reader",
        manuscript_path=ROOT / "sample-content/ep01-gongban-duanwen.md",
        export_root=tmp_path / "exports",
        tts_provider="mock",
    )
    return package


def test_vip_health():
    data = execute_vip_tool("vip_health")
    assert data["ok"] is True
    assert data["status"] == "ok"
    assert "version" in data


def test_vip_list_ips():
    data = execute_vip_tool("vip_list_ips")
    assert data["ok"] is True
    assert "demo-reader" in data["ips"]


def test_vip_rights_check_ok_and_block():
    ok = execute_vip_tool(
        "vip_rights_check",
        manuscript_path=str(ROOT / "sample-content/ep01-gongban-duanwen.md"),
    )
    assert ok["ok"] is True
    assert ok["rights_ok"] is True

    bad = execute_vip_tool(
        "vip_rights_check",
        manuscript_path=str(ROOT / "sample-content/ep00-blocked-unauthorized.md"),
    )
    assert bad["ok"] is True
    assert bad["rights_ok"] is False


def test_vip_list_and_get_and_guide(produced):
    listed = execute_vip_tool("vip_list_episodes", ip_id="demo-reader")
    assert listed["ok"] is True
    assert any(e["episode_id"] == produced.episode_id for e in listed["episodes"])

    detail = execute_vip_tool(
        "vip_get_episode",
        ip_id=produced.ip_id,
        episode_id=produced.episode_id,
    )
    assert detail["ok"] is True
    assert detail["episode"]["status"] == "produced"

    guide = execute_vip_tool(
        "vip_get_upload_guide",
        ip_id=produced.ip_id,
        episode_id=produced.episode_id,
    )
    assert guide["ok"] is True
    assert "网易云" in guide["text"] or "AI" in guide["text"]


def test_unknown_tool():
    data = execute_vip_tool("vip_not_a_tool")
    assert data["ok"] is False


def test_write_requires_confirm():
    data = execute_vip_tool(
        "vip_produce",
        ip_id="demo-reader",
        manuscript_path="sample-content/ep01-gongban-duanwen.md",
        confirm=False,
    )
    assert data["ok"] is False
    assert "confirm" in data["error"]
