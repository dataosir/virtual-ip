from pathlib import Path

import pytest

from app.services.manuscript_loader import load_manuscript
from app.services.pipeline import PipelineError, produce_episode
from app.services.rights_check import check_rights

ROOT = Path(__file__).resolve().parents[1]


def test_block_unauthorized():
    ms = load_manuscript(ROOT / "sample-content/ep00-blocked-unauthorized.md")
    verdict = check_rights(ms)
    assert not verdict.ok


def test_allow_original():
    ms = load_manuscript(ROOT / "sample-content/ep01-gongban-duanwen.md")
    verdict = check_rights(ms)
    assert verdict.ok
    assert ms.rights.kind == "original"


def test_pipeline_rejects_unauthorized(tmp_path: Path):
    with pytest.raises(PipelineError):
        produce_episode(
            ip_id="demo-reader",
            manuscript_path=ROOT / "sample-content/ep00-blocked-unauthorized.md",
            export_root=tmp_path,
            tts_provider="mock",
        )


def test_pipeline_produce_mock(tmp_path: Path):
    package = produce_episode(
        ip_id="demo-reader",
        manuscript_path=ROOT / "sample-content/ep01-gongban-duanwen.md",
        export_root=tmp_path,
        tts_provider="mock",
    )
    assert package.audio_path.is_file()
    assert package.upload_guide_path.is_file()
    assert "AI" in package.disclosure or "合成" in package.disclosure
