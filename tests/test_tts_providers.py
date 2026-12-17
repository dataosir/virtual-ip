from pathlib import Path

import pytest

from app.services.tts_providers import (
    get_provider,
    list_provider_names,
    resolve_provider_chain,
)
from app.services.tts_providers.base import SynthesizeRequest
from app.services.tts_providers.cosyvoice import CosyVoiceProvider, _pcm_s16le_to_wav
from app.services.tts_providers.edge import normalize_edge_text
from app.services.expressiveness import resolve_instruct, resolve_prosody


def test_normalize_edge_text_softens_punctuation():
    t = normalize_edge_text("他说：「你好——世界…」")
    assert "「" not in t and "」" not in t
    assert "——" not in t
    assert "…" not in t


def test_normalize_edge_text_drops_dash_only():
    assert normalize_edge_text("---") == ""
    assert normalize_edge_text("| --- |") == ""



def test_registry_lists_core_providers():
    names = set(list_provider_names())
    assert {"edge", "mock", "cosyvoice"} <= names


def test_get_provider_unknown():
    with pytest.raises(ValueError, match="不支持"):
        get_provider("nope")


def test_resolve_chain_with_fallback(monkeypatch):
    monkeypatch.setattr("app.services.tts_providers.TTS_FALLBACK", "edge")
    chain = resolve_provider_chain("mock")
    assert [p.name for p in chain] == ["mock", "edge"]


def test_resolve_instruct_priority():
    profile = resolve_prosody({"preset": "gentle_girl"})
    assert "女生" in resolve_instruct(profile=profile) or "温柔" in resolve_instruct(
        profile=profile
    )
    assert resolve_instruct(ip_instruct="IP 专属指令", profile=profile) == "IP 专属指令"


def test_mock_provider_writes_wav(tmp_path: Path):
    import asyncio

    eng = get_provider("mock")
    out = asyncio.run(
        eng.synthesize(SynthesizeRequest(text="你好。", out_path=tmp_path / "a.mp3"))
    )
    assert out.suffix == ".wav"
    assert out.is_file()


def test_pcm_to_wav(tmp_path: Path):
    # 0.1s silence @ 24k
    pcm = b"\x00\x00" * 2400
    out = tmp_path / "x.wav"
    _pcm_s16le_to_wav(pcm, out, sample_rate=24000)
    assert out.is_file()
    assert out.stat().st_size > 44


def test_cosyvoice_available_requires_url_and_ref(monkeypatch, tmp_path: Path):
    eng = CosyVoiceProvider()
    monkeypatch.setattr("app.services.tts_providers.cosyvoice.COSYVOICE_URL", "")
    assert eng.available() is False

    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"RIFF" + b"\x00" * 40)
    monkeypatch.setattr(
        "app.services.tts_providers.cosyvoice.COSYVOICE_URL", "http://127.0.0.1:50000"
    )
    monkeypatch.setattr(
        "app.services.tts_providers.cosyvoice.COSYVOICE_REF_WAV", str(ref)
    )
    assert eng.available() is True


def test_cosyvoice_http_success(monkeypatch, tmp_path: Path):
    import asyncio

    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"RIFF" + b"\x00" * 40)
    pcm = b"\x00\x00" * 4800

    class _Resp:
        status_code = 200
        content = pcm
        text = ""

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, files=None):
            assert "inference_instruct2" in url
            assert data["tts_text"]
            assert data["instruct_text"]
            return _Resp()

    monkeypatch.setattr("app.services.tts_providers.cosyvoice.httpx.AsyncClient", _Client)
    monkeypatch.setattr(
        "app.services.tts_providers.cosyvoice.COSYVOICE_URL", "http://127.0.0.1:50000"
    )
    monkeypatch.setattr(
        "app.services.tts_providers.cosyvoice.COSYVOICE_REF_WAV", str(ref)
    )

    eng = CosyVoiceProvider()
    out = asyncio.run(
        eng.synthesize(
            SynthesizeRequest(
                text="今天天气很好。",
                out_path=tmp_path / "out.mp3",
                instruct="温柔地念",
                voice_ref=ref,
            )
        )
    )
    assert out.suffix == ".wav"
    assert out.is_file()


def test_health_exposes_tts_providers():
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).get("/api/health").json()
    assert "cosyvoice" in body["tts_providers"]
    assert "active" in body["tts"]


def _make_wav_bytes(seconds: float = 0.05, rate: int = 24000) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


def test_registry_includes_qwen():
    assert "qwen" in list_provider_names()


def test_qwen_available_requires_api_key(monkeypatch):
    from app.services.tts_providers.qwen import QwenTtsProvider

    eng = QwenTtsProvider()
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_API_KEY", "")
    assert eng.available() is False
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_API_KEY", "sk-test")
    assert eng.available() is True


def test_qwen_resolve_voice_falls_back_from_edge_name(monkeypatch):
    from app.services.tts_providers.qwen import QwenTtsProvider

    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_VOICE", "Cherry")
    eng = QwenTtsProvider()
    assert eng.resolve_voice("zh-CN-XiaoxiaoNeural") == "Cherry"
    assert eng.resolve_voice("") == "Cherry"
    assert eng.resolve_voice("Serena") == "Serena"


def test_qwen_split_text_respects_limit_and_breaks_on_punctuation():
    from app.services.tts_providers.qwen import _split_text

    text = "第一句话。" * 120
    chunks = _split_text(text, 100)
    assert len(chunks) > 1
    assert all(len(c) <= 100 for c in chunks)
    assert all(c.endswith("。") for c in chunks[:-1])
    assert "".join(chunks) == text


def test_qwen_http_success_downloads_wav(monkeypatch, tmp_path: Path):
    import asyncio

    from app.services.tts_providers.qwen import QwenTtsProvider

    wav = _make_wav_bytes()
    captured: dict = {}

    class _PostResp:
        status_code = 200
        text = ""

        def json(self):
            return {
                "status_code": 200,
                "output": {
                    "audio": {
                        "url": "https://oss.example.com/a.wav?Expires=1",
                        "data": "",
                    }
                },
            }

    class _GetResp:
        status_code = 200
        content = wav
        headers = {"content-type": "audio/wav"}

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return _PostResp()

        async def get(self, url):
            captured["download_url"] = url
            return _GetResp()

    monkeypatch.setattr("app.services.tts_providers.qwen.httpx.AsyncClient", _Client)
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_API_KEY", "sk-test")
    monkeypatch.setattr(
        "app.services.tts_providers.qwen.QWEN_TTS_BASE_URL",
        "https://dashscope.aliyuncs.com/api/v1",
    )
    monkeypatch.setattr(
        "app.services.tts_providers.qwen.QWEN_TTS_MODEL", "qwen3-tts-flash"
    )
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_VOICE", "Cherry")
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_LANGUAGE", "Chinese")

    eng = QwenTtsProvider()
    out = asyncio.run(
        eng.synthesize(
            SynthesizeRequest(
                text="今天天气很好。",
                out_path=tmp_path / "out.mp3",
                voice="zh-CN-XiaoxiaoNeural",
            )
        )
    )
    assert captured["url"].endswith("/services/aigc/multimodal-generation/generation")
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    assert captured["json"] == {
        "model": "qwen3-tts-flash",
        "input": {"text": "今天天气很好。", "voice": "Cherry", "language_type": "Chinese"},
    }
    assert captured["download_url"].startswith("https://oss.example.com/")
    assert out.suffix == ".wav"
    assert out.read_bytes() == wav


def test_qwen_http_error_surfaces_code(monkeypatch, tmp_path: Path):
    import asyncio
    import json

    from app.services.tts_providers.qwen import QwenTtsProvider

    class _Resp:
        status_code = 400
        text = '{"code": "InvalidParameter", "message": "voice not found", "request_id": "req-1"}'

        def json(self):
            return json.loads(self.text)

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            return _Resp()

    monkeypatch.setattr("app.services.tts_providers.qwen.httpx.AsyncClient", _Client)
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_API_KEY", "sk-test")

    eng = QwenTtsProvider()
    with pytest.raises(RuntimeError, match="InvalidParameter"):
        asyncio.run(
            eng.synthesize(
                SynthesizeRequest(text="你好。", out_path=tmp_path / "out.mp3")
            )
        )


def test_qwen_health_exposes_config_status():
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).get("/api/health").json()
    assert "qwen" in body["tts"]
    assert "api_key_configured" in body["tts"]["qwen"]
    assert "model" in body["tts"]["qwen"]
