from app.models.domain import IpProfile
from app.services.labeling import build_spoken_script, resolve_disclosure


def test_disclosure_prepended():
    script = build_spoken_script(
        body="正文第一句。",
        disclosure="本节目由 AI 合成。",
        enabled=True,
    )
    assert script.startswith("本节目由 AI 合成")
    assert "正文第一句" in script


def test_ip_disclosure_override():
    ip = IpProfile(
        id="x",
        display_name="x",
        persona="",
        voice_scheme="synthetic_original",
        voice_id="v",
        disclosure_line="数字人甲朗读。",
    )
    assert resolve_disclosure(ip) == "数字人甲朗读。"
