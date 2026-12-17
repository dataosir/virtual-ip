from pathlib import Path

from app.models.domain import IpProfile, Manuscript, RightsInfo
from app.services.export import UPLOAD_CHANNELS, build_upload_guide, write_export_package


def test_build_upload_guide_covers_channels():
    ip = IpProfile(
        id="demo-reader",
        display_name="砚书",
        persona="温和",
        voice_scheme="synthetic_original",
        voice_id="zh-CN-XiaoxiaoNeural",
        disclosure_line="AI",
        taboos=["不克隆"],
    )
    ms = Manuscript(
        episode_id="ep01",
        title="雨停之后",
        body="正文",
        rights=RightsInfo(kind="original", source="自撰"),
        path=Path("ch01.md"),
    )
    text = build_upload_guide(ip, ms, "本节目由 AI 合成。", "ch01.mp3")
    assert "网易云" in text
    assert "小宇宙" in text
    assert "ch01.mp3" in text
    assert "AI" in text
    assert {c["id"] for c in UPLOAD_CHANNELS} >= {"netease", "xiaoyuzhou"}


def test_write_export_writes_both_guide_names(tmp_path: Path):
    ip = IpProfile(
        id="demo-reader",
        display_name="砚书",
        persona="温和",
        voice_scheme="synthetic_original",
        voice_id="v",
        disclosure_line="AI",
        taboos=[],
    )
    ms = Manuscript(
        episode_id="ep-x",
        title="t",
        body="hi",
        rights=RightsInfo(kind="original", source="x"),
        path=tmp_path / "my-ep.md",
    )
    raw = tmp_path / "raw.wav"
    raw.write_bytes(b"RIFF")
    export_dir = tmp_path / "out"
    pkg = write_export_package(
        export_dir=export_dir,
        ip=ip,
        manuscript=ms,
        audio_path=raw,
        disclosure="AI",
        spoken_script="hi",
    )
    assert (export_dir / "upload-guide.md").is_file()
    assert (export_dir / "netease-upload.md").is_file()
    assert "小宇宙" in (export_dir / "upload-guide.md").read_text(encoding="utf-8")
    assert pkg.audio_path.name.startswith("my-ep")
    meta = (export_dir / "meta.json").read_text(encoding="utf-8")
    assert "xiaoyuzhou" in meta
