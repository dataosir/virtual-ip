from app.services.prosody import ProsodySegment
from app.services.tts import _merge_segments_for_slow_tts


def test_merge_reduces_tiny_segments():
    segs = [
        ProsodySegment(text="甲句。", pause_after_ms=400),
        ProsodySegment(text="乙句。", pause_after_ms=400),
        ProsodySegment(text="丙句很长一点用来凑字数。", pause_after_ms=800),
    ]
    merged = _merge_segments_for_slow_tts(segs, max_chars=20)
    assert len(merged) < len(segs)
    assert all(s.text for s in merged)
    assert "".join(s.text for s in merged) == "".join(s.text for s in segs)


def test_merge_keeps_single():
    segs = [ProsodySegment(text="一整段。", pause_after_ms=0)]
    assert _merge_segments_for_slow_tts(segs, max_chars=10) == segs
