from app.services.prosody import ProsodySegment
from app.services.tts import (
    _coalesce_segments_for_fast_tts,
    _merge_segments_for_slow_tts,
)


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


def test_fast_coalesce_merges_sentences_keeps_paragraph_pause():
    segs = [
        ProsodySegment(text="甲句。", pause_after_ms=380),
        ProsodySegment(text="乙句。", pause_after_ms=700),
        ProsodySegment(text="丙句。", pause_after_ms=380),
        ProsodySegment(text="丁句。", pause_after_ms=0),
    ]
    merged = _coalesce_segments_for_fast_tts(
        segs, max_chars=100, pause_split_ms=550
    )
    assert [s.text for s in merged] == ["甲句。乙句。", "丙句。丁句。"]
    assert [s.pause_after_ms for s in merged] == [700, 0]


def test_fast_coalesce_splits_by_size_and_preserves_boundary_pause():
    segs = [
        ProsodySegment(text="甲。", pause_after_ms=380),
        ProsodySegment(text="乙。", pause_after_ms=380),
        ProsodySegment(text="丙。", pause_after_ms=380),
    ]
    merged = _coalesce_segments_for_fast_tts(
        segs, max_chars=4, pause_split_ms=550
    )
    assert [s.text for s in merged] == ["甲。乙。", "丙。"]
    assert [s.pause_after_ms for s in merged] == [380, 380]


def test_fast_coalesce_splits_on_explicit_long_pause():
    segs = [
        ProsodySegment(text="甲句。", pause_after_ms=900),
        ProsodySegment(text="乙句。", pause_after_ms=0),
    ]
    merged = _coalesce_segments_for_fast_tts(
        segs, max_chars=100, pause_split_ms=550
    )
    assert [s.text for s in merged] == ["甲句。", "乙句。"]
    assert [s.pause_after_ms for s in merged] == [900, 0]
