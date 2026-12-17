from app.services.prosody import (
    enrich_spoken_script,
    is_speakable,
    parse_prosody_segments,
    sanitize_for_speech,
    strip_pause_markers,
)


def test_enrich_inserts_sentence_and_paragraph_pauses():
    text = "第一句。第二句。\n\n下一段。"
    out = enrich_spoken_script(text, sentence_pause_ms=300, paragraph_pause_ms=600)
    assert "[pause:300]" in out
    assert "[pause:600]" in out
    segs = parse_prosody_segments(out)
    assert len(segs) >= 2
    assert all(s.text for s in segs)


def test_explicit_author_pause():
    text = "前半句{{pause:900}}后半句。"
    out = enrich_spoken_script(text, sentence_pause_ms=200)
    assert "[pause:900]" in out
    segs = parse_prosody_segments(out)
    assert segs[0].pause_after_ms == 900


def test_disclosure_ellipsis_to_pause():
    text = "本节目由 AI 合成。 …… 正文开始。"
    out = enrich_spoken_script(text, disclosure_pause_ms=550, sentence_pause_ms=300)
    assert "[pause:550]" in out
    assert "……" not in out or "[pause:" in out


def test_strip_markers():
    assert (
        strip_pause_markers("你好[pause:300]世界{{pause:100}}")
        == "你好 世界"
    )


def test_parse_merges_leading_pause_into_previous():
    segs = parse_prosody_segments("甲[pause:100][pause:200]乙")
    assert len(segs) == 2
    assert segs[0].pause_after_ms == 200


def test_sanitize_strips_markdown_hr_and_table_sep():
    raw = (
        "标题\n\n---\n\n"
        "| 类型 | 数量 |\n"
        "| --- | --- |\n"
        "| Word | 12 |\n\n"
        "## 一、题源\n\n"
        "- [ ] **准备生日礼物** · 字符串\n"
        "详见 [练习本](https://example.com)。\n"
    )
    out = sanitize_for_speech(raw)
    assert "---" not in out
    assert "|" not in out
    assert "##" not in out
    assert "准备生日礼物" in out
    assert "题源" in out
    assert "练习本" in out
    assert "https://" not in out
    assert is_speakable(out)


def test_parse_skips_dash_only_segments():
    segs = parse_prosody_segments("前言。[pause:300]---[pause:400]正文。")
    assert len(segs) == 2
    assert segs[0].text.startswith("前言")
    assert segs[0].pause_after_ms == 400
    assert "正文" in segs[1].text
    assert all("---" not in s.text for s in segs)


def test_is_speakable_rejects_hr():
    assert not is_speakable("---")
    assert not is_speakable("| --- | --- |")
    assert is_speakable("题源总览")
