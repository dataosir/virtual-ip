"""TTS provider 契约：管线只依赖此接口，新增引擎不改 pipeline。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class SynthesizeRequest:
    """一次「纯文本 → 音频文件」请求（不含段间静音；静音由编排层插）。"""

    text: str
    out_path: Path
    voice: str = ""
    rate: str = "+0%"
    pitch: str = "+0Hz"
    # CosyVoice / 参考音条件引擎
    instruct: str = ""
    voice_ref: Path | None = None
    index: int = 0
    jitter: bool = True


@runtime_checkable
class TtsProvider(Protocol):
    name: str

    async def synthesize(self, req: SynthesizeRequest) -> Path:
        """写出音频文件，返回实际路径（后缀可能变为 .wav/.mp3）。"""
        ...

    def available(self) -> bool:
        """本进程能否调用（配置齐全；不强制探活远端）。"""
        ...
