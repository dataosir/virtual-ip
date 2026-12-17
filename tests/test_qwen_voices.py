from __future__ import annotations

import asyncio
import base64
import io
import wave
from pathlib import Path

import pytest


def _make_wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x00" * 240)
    return buf.getvalue()


class _Resp:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, handler):
        self._handler = handler
        self.calls: list[dict] = []

    def factory(self):
        handler = self._handler
        calls = self.calls

        class _C:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, json=None, headers=None):
                calls.append({"url": url, "json": json, "headers": headers})
                result = handler(url, json or {})
                if isinstance(result, Exception):
                    raise result
                return result

        return _C


def _patch_key(monkeypatch):
    monkeypatch.setattr("app.services.qwen_voices.QWEN_TTS_API_KEY", "sk-test")
    monkeypatch.setattr(
        "app.services.qwen_voices.QWEN_TTS_BASE_URL",
        "https://dashscope.aliyuncs.com/api/v1",
    )
    monkeypatch.setattr("app.services.qwen_voices.QWEN_VOICE_PREFIX", "vip")
    monkeypatch.setattr(
        "app.services.qwen_voices.QWEN_VOICE_TARGET_MODEL",
        "qwen-audio-3.1-tts-flash",
    )


def test_infer_target_model_and_prefix_validation():
    from app.services.qwen_voices import (
        QwenVoiceValidationError,
        infer_target_model,
        normalize_prefix,
    )

    assert (
        infer_target_model("qwen-audio-3.1-tts-flash-vd-vip-abcd")
        == "qwen-audio-3.1-tts-flash"
    )
    assert infer_target_model("cosyvoice-v2-myvoice-123") == "cosyvoice-v2"
    assert infer_target_model("Cherry") is None
    assert normalize_prefix("abc1") == "abc1"
    with pytest.raises(QwenVoiceValidationError):
        normalize_prefix("bad-prefix!")


def test_audio_bytes_to_data_uri_validates():
    from app.services.qwen_voices import (
        QwenVoiceValidationError,
        audio_bytes_to_data_uri,
    )

    uri = audio_bytes_to_data_uri(b"abc", "ref.wav")
    assert uri == "data:audio/wav;base64," + base64.b64encode(b"abc").decode()
    with pytest.raises(QwenVoiceValidationError):
        audio_bytes_to_data_uri(b"abc", "ref.ogg")
    with pytest.raises(QwenVoiceValidationError):
        audio_bytes_to_data_uri(b"", "ref.wav")


def test_create_design_voice_calls_customization_and_decodes_preview(monkeypatch):
    from app.services.qwen_voices import create_design_voice

    _patch_key(monkeypatch)
    wav = _make_wav_bytes()
    fake = _FakeClient(
        lambda url, body: _Resp(
            {
                "request_id": "req-1",
                "output": {
                    "voice_id": "qwen-audio-3.1-tts-flash-vd-vip-x1",
                    "target_model": "qwen-audio-3.1-tts-flash",
                    "preview_audio": {
                        "data": base64.b64encode(wav).decode(),
                        "sample_rate": 24000,
                        "response_format": "wav",
                    },
                },
                "usage": {"characters": 10},
            }
        )
    )
    monkeypatch.setattr(
        "app.services.qwen_voices.httpx.AsyncClient", fake.factory()
    )

    result = asyncio.run(
        create_design_voice(
            voice_prompt="年轻温柔的女生，语速偏慢",
            preview_text="大家好，这里是今天的读书时间，欢迎收听。",
            language_hints=["zh"],
        )
    )
    assert result["voice_id"] == "qwen-audio-3.1-tts-flash-vd-vip-x1"
    assert result["preview_audio"] == wav
    assert result["preview_format"] == "wav"
    call = fake.calls[0]
    assert call["url"].endswith("/services/audio/tts/customization")
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert call["json"]["model"] == "voice-enrollment"
    assert call["json"]["input"]["action"] == "create_voice"
    assert call["json"]["input"]["target_model"] == "qwen-audio-3.1-tts-flash"
    assert call["json"]["input"]["prefix"] == "vip"
    assert call["json"]["parameters"] == {
        "sample_rate": 24000,
        "response_format": "wav",
    }


def test_create_design_voice_validation_errors():
    from app.services.qwen_voices import (
        QwenVoiceValidationError,
        create_design_voice,
    )

    with pytest.raises(QwenVoiceValidationError):
        asyncio.run(create_design_voice(voice_prompt="", preview_text="x" * 20))
    with pytest.raises(QwenVoiceValidationError):
        asyncio.run(create_design_voice(voice_prompt="p", preview_text="too short"))
    with pytest.raises(QwenVoiceValidationError):
        asyncio.run(
            create_design_voice(
                voice_prompt="p",
                preview_text="这是一个长度合格的试听文本内容。",
                sample_rate=22050,
            )
        )


def test_create_clone_voice_sends_audio_and_options(monkeypatch):
    from app.services.qwen_voices import create_clone_voice

    _patch_key(monkeypatch)
    fake = _FakeClient(
        lambda url, body: _Resp(
            {
                "request_id": "req-2",
                "output": {"voice_id": "qwen-audio-3.1-tts-flash-vip-cl1"},
            }
        )
    )
    monkeypatch.setattr(
        "app.services.qwen_voices.httpx.AsyncClient", fake.factory()
    )
    data_uri = "data:audio/wav;base64," + base64.b64encode(b"wav").decode()
    result = asyncio.run(
        create_clone_voice(
            audio_source=data_uri,
            language_hints=["zh"],
            max_prompt_audio_length=12.5,
            enable_preprocess=True,
            enable_volume_normalization=False,
        )
    )
    assert result["voice_id"] == "qwen-audio-3.1-tts-flash-vip-cl1"
    inp = fake.calls[0]["json"]["input"]
    assert inp["action"] == "create_voice"
    assert inp["audio"] == data_uri
    assert inp["language_hints"] == ["zh"]
    assert inp["max_prompt_audio_length"] == 12.5
    assert inp["enable_preprocess"] is True
    assert inp["enable_volume_normalization"] == "false"


def test_create_clone_voice_rejects_bad_source():
    from app.services.qwen_voices import (
        QwenVoiceValidationError,
        create_clone_voice,
    )

    with pytest.raises(QwenVoiceValidationError):
        asyncio.run(create_clone_voice(audio_source="ftp://x/a.wav"))
    with pytest.raises(QwenVoiceValidationError):
        asyncio.run(
            create_clone_voice(
                audio_source="https://example.com/a.wav",
                max_prompt_audio_length=1.0,
            )
        )


def test_list_query_delete_and_poll(monkeypatch):
    from app.services.qwen_voices import (
        QwenVoiceError,
        delete_voice,
        list_voices,
        poll_voice_ready,
        query_voice,
    )

    _patch_key(monkeypatch)

    def handler(url, body):
        action = body["input"]["action"]
        if action == "list_voice":
            return _Resp(
                {
                    "request_id": "req-l",
                    "output": {"voice_list": [{"voice_id": "v1", "status": "OK"}]},
                }
            )
        if action == "query_voice":
            return _Resp(
                {
                    "request_id": "req-q",
                    "output": {
                        "voice_id": body["input"]["voice_id"],
                        "status": "OK",
                        "target_model": "qwen-audio-3.1-tts-flash",
                    },
                }
            )
        if action == "delete_voice":
            return _Resp({"request_id": "req-d", "output": {}})
        raise AssertionError(action)

    fake = _FakeClient(handler)
    monkeypatch.setattr(
        "app.services.qwen_voices.httpx.AsyncClient", fake.factory()
    )
    listed = asyncio.run(list_voices(prefix="vip", page_index=0, page_size=5))
    assert listed["voices"][0]["voice_id"] == "v1"
    queried = asyncio.run(query_voice("v1"))
    assert queried["voice"]["status"] == "OK"
    polled = asyncio.run(poll_voice_ready("v1", timeout_sec=0.1, interval_sec=0.01))
    assert polled["status"] == "OK"
    removed = asyncio.run(delete_voice("v1"))
    assert removed["ok"] is True

    def undeployed(url, body):
        return _Resp(
            {
                "request_id": "req-u",
                "output": {"voice_id": "v1", "status": "UNDEPLOYED"},
            }
        )

    fake2 = _FakeClient(undeployed)
    monkeypatch.setattr(
        "app.services.qwen_voices.httpx.AsyncClient", fake2.factory()
    )
    with pytest.raises(QwenVoiceError):
        asyncio.run(poll_voice_ready("v1", timeout_sec=0.1, interval_sec=0.01))


def test_qwen_provider_routes_custom_voice_to_speech_synthesizer(
    monkeypatch, tmp_path: Path
):
    from app.services.tts_providers.base import SynthesizeRequest
    from app.services.tts_providers.qwen import QwenTtsProvider

    wav = _make_wav_bytes()
    captured: dict = {}

    class _Resp2:
        status_code = 200
        text = '{"status_code": 200}'

        def json(self):
            return {
                "status_code": 200,
                "output": {"audio": {"url": "https://oss.example.com/c.wav"}},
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
            return _Resp2()

        async def get(self, url):
            return _GetResp()

    monkeypatch.setattr("app.services.tts_providers.qwen.httpx.AsyncClient", _Client)
    monkeypatch.setattr("app.services.tts_providers.qwen.QWEN_TTS_API_KEY", "sk-test")
    monkeypatch.setattr(
        "app.services.tts_providers.qwen.QWEN_TTS_BASE_URL",
        "https://dashscope.aliyuncs.com/api/v1",
    )

    eng = QwenTtsProvider()
    out = asyncio.run(
        eng.synthesize(
            SynthesizeRequest(
                text="这是定制音色的测试。",
                out_path=tmp_path / "out.wav",
                voice="qwen-audio-3.1-tts-flash-vd-vip-x1",
            )
        )
    )
    assert captured["url"].endswith("/services/audio/tts/SpeechSynthesizer")
    assert captured["json"] == {
        "model": "qwen-audio-3.1-tts-flash",
        "input": {
            "text": "这是定制音色的测试。",
            "voice": "qwen-audio-3.1-tts-flash-vd-vip-x1",
            "format": "wav",
            "sample_rate": 24000,
        },
    }
    assert out.read_bytes() == wav


def test_api_qwen_voice_design_and_preview(monkeypatch, tmp_path: Path):
    from fastapi.testclient import TestClient

    import app.main as main_mod

    wav = _make_wav_bytes()

    async def fake_create_design_voice(**kwargs):
        return {
            "voice_id": "qwen-audio-3.1-tts-flash-vd-vip-api",
            "target_model": "qwen-audio-3.1-tts-flash",
            "preview_audio": wav,
            "preview_format": "wav",
            "sample_rate": 24000,
            "request_id": "req-api",
            "usage": {},
        }

    async def fake_poll(voice_id, **kwargs):
        return {
            "voice": {"voice_id": voice_id, "status": "OK"},
            "status": "OK",
            "request_id": "req-api",
        }

    monkeypatch.setattr(main_mod, "create_design_voice", fake_create_design_voice)
    monkeypatch.setattr(main_mod, "poll_voice_ready", fake_poll)
    monkeypatch.setattr(main_mod, "VOICE_PREVIEW_DIR", tmp_path / "previews")

    with TestClient(main_mod.app) as client:
        resp = client.post(
            "/api/qwen/voices/design",
            json={
                "voice_prompt": "温柔女声",
                "preview_text": "大家好，这里是今天的节目试听内容。",
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["voice_id"] == "qwen-audio-3.1-tts-flash-vd-vip-api"
        assert body["ready"] is True
        assert body["preview_audio_url"] == (
            "/api/qwen/voices/qwen-audio-3.1-tts-flash-vd-vip-api/preview"
        )
        audio_resp = client.get(body["preview_audio_url"])
        assert audio_resp.status_code == 200
        assert audio_resp.headers["content-type"].startswith("audio/wav")
        assert audio_resp.content == wav

        bad = client.post(
            "/api/qwen/voices/clone",
            data={"consent": "false"},
        )
        assert bad.status_code == 400


def test_api_qwen_voice_clone_requires_consent(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main_mod

    async def fake_create_clone_voice(**kwargs):
        return {
            "voice_id": "qwen-audio-3.1-tts-flash-vip-api2",
            "target_model": "qwen-audio-3.1-tts-flash",
            "request_id": "req-c",
            "usage": {},
        }

    async def fake_poll(voice_id, **kwargs):
        return {
            "voice": {"voice_id": voice_id, "status": "DEPLOYING"},
            "status": "DEPLOYING",
            "request_id": "req-c",
        }

    monkeypatch.setattr(main_mod, "create_clone_voice", fake_create_clone_voice)
    monkeypatch.setattr(main_mod, "poll_voice_ready", fake_poll)

    with TestClient(main_mod.app) as client:
        denied = client.post(
            "/api/qwen/voices/clone",
            files={"audio": ("ref.wav", _make_wav_bytes(), "audio/wav")},
        )
        assert denied.status_code == 400
        ok = client.post(
            "/api/qwen/voices/clone",
            data={"consent": "true", "language_hint": "zh"},
            files={"audio": ("ref.wav", _make_wav_bytes(), "audio/wav")},
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["voice_id"] == "qwen-audio-3.1-tts-flash-vip-api2"
        assert body["ready"] is False
        assert body["status"] == "DEPLOYING"
