from app.services.expressiveness import (
    list_presets,
    resolve_prosody,
    segment_rate_pitch,
)
from app.services.labeling import build_spoken_script


def test_list_presets_includes_gentle_girl():
    ids = {p["id"] for p in list_presets()}
    assert "gentle_girl" in ids
    assert "warm_friend" in ids
    assert "literary" in ids
    assert "neutral" in ids


def test_resolve_prosody_override_and_yaml():
    profile = resolve_prosody({"preset": "neutral", "rate": "-8%"})
    assert profile.preset == "neutral"
    assert profile.rate == "-8%"
    assert profile.jitter is False

    overridden = resolve_prosody({"preset": "neutral"}, preset_override="gentle_girl")
    assert overridden.preset == "gentle_girl"
    assert overridden.rate == "-8%"
    assert overridden.pitch == "+5Hz"
    assert overridden.jitter is True


def test_segment_rate_pitch_question_and_jitter_deterministic():
    r1, p1 = segment_rate_pitch(
        "你还好吗？",
        base_rate="-12%",
        base_pitch="-3Hz",
        index=0,
        jitter=True,
    )
    r2, p2 = segment_rate_pitch(
        "你还好吗？",
        base_rate="-12%",
        base_pitch="-3Hz",
        index=0,
        jitter=True,
    )
    assert (r1, p1) == (r2, p2)
    # 问句抬高音高，相对基线
    assert int(p1.replace("Hz", "")) > -3


def test_labeling_uses_profile_pause_ms():
    from app.services.expressiveness import ProsodyProfile

    profile = ProsodyProfile(
        preset="warm_friend",
        sentence_pause_ms=777,
        paragraph_pause_ms=900,
        disclosure_pause_ms=700,
    )
    script = build_spoken_script(
        body="第一句。第二句。",
        disclosure="标识",
        prosody_profile=profile,
    )
    assert "[pause:777]" in script


def test_health_exposes_reading_presets():
    from fastapi.testclient import TestClient

    from app.main import app

    res = TestClient(app).get("/api/health")
    assert res.status_code == 200
    presets = res.json().get("reading_presets") or []
    assert any(p.get("id") == "gentle_girl" for p in presets)
