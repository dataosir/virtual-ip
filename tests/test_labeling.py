from app.models.domain import IpProfile
from app.services.labeling import build_spoken_script, resolve_disclosure


def test_disclosure_prepended():
    script = build_spoken_script(
        body="正文第一句。",
        disclosure="本节目由 AI 合成。",
        enabled=True,
        prosody=True,
    )
    assert script.startswith("本节目由 AI 合成")
    assert "正文第一句" in script
    assert "[pause:" in script


def test_disclosure_without_prosody():
    script = build_spoken_script(
        body="正文。",
        disclosure="标识。",
        enabled=True,
        prosody=False,
    )
    assert "……" in script
    assert "[pause:" not in script


def test_markdown_hr_not_in_spoken_script():
    body = "开场。\n\n---\n\n## 一、题源\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    script = build_spoken_script(
        body=body,
        disclosure="本节目由 AI 合成。",
        enabled=True,
        prosody=True,
    )
    assert "---" not in script
    assert "题源" in script
    from app.services.prosody import parse_prosody_segments

    segs = parse_prosody_segments(script)
    assert segs
    assert all("---" not in s.text for s in segs)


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
