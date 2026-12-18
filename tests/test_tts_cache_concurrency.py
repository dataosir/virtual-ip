from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from app.services import tts, tts_cache
from app.services.tts_concurrency import (
    AdaptiveConcurrency,
    recommended_limit,
    remember_limit,
    reset_recommendations,
)


class _FakeMp3Provider:
    name = "mock"

    def __init__(self) -> None:
        self.calls = 0

    def available(self) -> bool:
        return True

    async def synthesize(self, req):
        self.calls += 1
        out = Path(req.out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"ID3fake-segment-" + str(self.calls).encode())
        return out


def _enable_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.config.TTS_CACHE_ENABLED", True)
    monkeypatch.setattr("app.config.TTS_CACHE_DIR", tmp_path / "tts-cache")
    monkeypatch.setattr("app.config.TTS_CACHE_MAX_MB", 64)
    monkeypatch.setattr("app.config.TTS_CACHE_TTL_DAYS", 30)
    tts_cache.reset_prune_state()


def test_single_segment_cache_hit_and_invalidation(tmp_path, monkeypatch):
    _enable_cache(tmp_path, monkeypatch)
    fake = _FakeMp3Provider()
    monkeypatch.setattr(tts, "resolve_provider_chain", lambda _name=None: [fake])

    out1 = tmp_path / "out1.mp3"
    res1 = asyncio.run(
        tts.synthesize_to_file("你好。", out1, voice="v1", provider="mock")
    )
    assert res1 == out1
    assert out1.is_file()
    assert fake.calls == 1
    first_bytes = out1.read_bytes()

    out2 = tmp_path / "out2.mp3"
    res2 = asyncio.run(
        tts.synthesize_to_file("你好。", out2, voice="v1", provider="mock")
    )
    assert res2 == out2
    assert out2.read_bytes() == first_bytes
    assert fake.calls == 1

    # 换音色应命中不同缓存键
    out3 = tmp_path / "out3.mp3"
    asyncio.run(tts.synthesize_to_file("你好。", out3, voice="v2", provider="mock"))
    assert fake.calls == 2


def test_corrupted_cache_entry_is_rebuilt(tmp_path, monkeypatch):
    _enable_cache(tmp_path, monkeypatch)
    fake = _FakeMp3Provider()
    monkeypatch.setattr(tts, "resolve_provider_chain", lambda _name=None: [fake])
    out = tmp_path / "a.mp3"
    asyncio.run(tts.synthesize_to_file("测试缓存。", out, voice="v1", provider="mock"))
    assert fake.calls == 1

    cache_files = list((tmp_path / "tts-cache").glob("*.mp3"))
    assert len(cache_files) == 1
    cache_files[0].write_bytes(b"")
    out2 = tmp_path / "b.mp3"
    asyncio.run(tts.synthesize_to_file("测试缓存。", out2, voice="v1", provider="mock"))
    assert fake.calls == 2
    assert out2.stat().st_size > 0


def test_cache_disabled_always_synthesizes(tmp_path, monkeypatch):
    _enable_cache(tmp_path, monkeypatch)
    monkeypatch.setattr("app.config.TTS_CACHE_ENABLED", False)
    fake = _FakeMp3Provider()
    monkeypatch.setattr(tts, "resolve_provider_chain", lambda _name=None: [fake])
    asyncio.run(tts.synthesize_to_file("你好。", tmp_path / "a.mp3", provider="mock"))
    asyncio.run(tts.synthesize_to_file("你好。", tmp_path / "b.mp3", provider="mock"))
    assert fake.calls == 2


def test_cache_key_changes_with_voice_ref_and_model_options(tmp_path, monkeypatch, ):
    _enable_cache(tmp_path, monkeypatch)
    ref1 = tmp_path / "ref1.wav"
    ref2 = tmp_path / "ref2.wav"
    ref1.write_bytes(b"RIFF-one")
    ref2.write_bytes(b"RIFF-two")
    base = dict(
        provider="cosyvoice",
        text="同一句话。",
        voice="v",
        rate="-5%",
        pitch="+0Hz",
        instruct="温柔",
        index=0,
        jitter=True,
        options=tts_cache.provider_cache_options("cosyvoice"),
    )
    k1 = tts_cache.build_cache_key(**base, voice_ref=ref1)
    k2 = tts_cache.build_cache_key(**base, voice_ref=ref2)
    assert k1 != k2
    # 非 edge 引擎忽略 jitter/index
    other_index = {**base, "index": 9}
    k3 = tts_cache.build_cache_key(**other_index, voice_ref=ref1)
    assert k3 == k1
    with_options = dict(base)
    with_options["options"] = {"model": "different"}
    assert tts_cache.build_cache_key(**with_options, voice_ref=ref1) != k1


def test_prune_cache_respects_ttl_and_capacity(tmp_path, monkeypatch):
    _enable_cache(tmp_path, monkeypatch)
    cache_dir = tmp_path / "tts-cache"
    cache_dir.mkdir()
    stale = cache_dir / "stale.mp3"
    fresh_old = cache_dir / "old.mp3"
    fresh_new = cache_dir / "new.mp3"
    stale.write_bytes(b"x" * 100)
    fresh_old.write_bytes(b"y" * 100)
    fresh_new.write_bytes(b"z" * 100)
    now = __import__("time").time()
    os.utime(stale, (now - 10 * 86400, now - 10 * 86400))
    os.utime(fresh_old, (now - 100, now - 100))
    os.utime(fresh_new, (now, now))
    result = tts_cache.prune_cache(ttl_days=5, max_bytes=150)
    assert result["removed"] >= 2
    assert not stale.exists()
    assert not fresh_old.exists()
    assert fresh_new.exists()
    assert result["bytes"] <= 150


def test_adaptive_concurrency_grows_and_backs_off():
    reset_recommendations()

    async def scenario() -> None:
        limiter = AdaptiveConcurrency(
            initial=2, minimum=1, maximum=4, slow_seconds=10.0
        )
        async with limiter.slot():
            pass
        assert limiter.limit == 2
        async with limiter.slot():
            pass
        assert limiter.limit == 3
        with pytest.raises(RuntimeError):
            async with limiter.slot():
                raise RuntimeError("provider failed")
        assert limiter.limit == 1

    asyncio.run(scenario())
    reset_recommendations()


def test_adaptive_concurrency_caps_parallel_tasks():
    async def scenario() -> int:
        limiter = AdaptiveConcurrency(
            initial=2, minimum=1, maximum=2, adaptive=False
        )
        active = 0
        peak = 0

        async def work() -> None:
            nonlocal active, peak
            async with limiter.slot():
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.01)
                active -= 1

        await asyncio.gather(*[work() for _ in range(8)])
        return peak

    assert asyncio.run(scenario()) == 2


def test_recommended_limit_persists_across_calls(monkeypatch):
    reset_recommendations()
    monkeypatch.setattr("app.config.TTS_SEGMENT_CONCURRENCY", 3)
    monkeypatch.setattr("app.config.TTS_SEGMENT_CONCURRENCY_MIN", 1)
    monkeypatch.setattr("app.config.TTS_SEGMENT_CONCURRENCY_MAX", 8)
    assert recommended_limit("edge") == 3
    remember_limit("edge", 2)
    assert recommended_limit("edge") == 2
    remember_limit("edge", 99)
    assert recommended_limit("edge") == 8
    reset_recommendations()
    assert recommended_limit("edge") == 3
