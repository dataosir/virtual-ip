from __future__ import annotations

import logging
import struct
import wave
from pathlib import Path

from app.services.tts_providers.base import SynthesizeRequest

logger = logging.getLogger(__name__)


class MockProvider:
    name = "mock"

    def available(self) -> bool:
        return True

    async def synthesize(self, req: SynthesizeRequest) -> Path:
        wav_path = req.out_path.with_suffix(".wav")
        duration_sec = max(1.0, min(3.0, len(req.text) / 200.0))
        sample_rate = 16000
        n_frames = int(sample_rate * duration_sec)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            silence = struct.pack("<h", 0)
            wf.writeframes(silence * n_frames)
        logger.warning("TTS mock: wrote silent wav %s", wav_path)
        return wav_path
