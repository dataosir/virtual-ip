#!/usr/bin/env python3
"""用 edge 生成临时 CosyVoice 参考干声（bootstrap，非正式 IP 声线）。

正式环境请换成自制/授权录制的干声，见 assets/voices/README.md。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DEFAULT_TEXT = (
    "你好，我是砚书。今天想轻轻念一段给你听。"
    "不用着急，我们一句一句来，好吗？"
)


async def _main(out: Path, voice: str, text: str) -> None:
    import edge_tts

    out.parent.mkdir(parents=True, exist_ok=True)
    # CosyVoice 侧常要 wav；先 mp3 再 ffmpeg，无 ffmpeg 则直接 wav 占位提示
    mp3 = out.with_suffix(".mp3")
    # 女声种子：略慢、略抬音高，避免压成中性男声感
    communicate = edge_tts.Communicate(text, voice=voice, rate="-8%", pitch="+4Hz")
    await communicate.save(str(mp3))

    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        mp3.rename(out.with_suffix(".mp3"))
        print(f"OK wrote {mp3}（无 ffmpeg，请自行转 16k wav）")
        return
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(mp3),
        "-ac",
        "1",
        "-ar",
        "16000",
        str(out),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    mp3.unlink(missing_ok=True)
    print(f"OK wrote {out}（临时种子；上架前请替换为授权干声）")


def main() -> int:
    p = argparse.ArgumentParser(description="Seed CosyVoice ref wav via edge-tts")
    p.add_argument(
        "--out",
        default=str(ROOT / "assets/voices/yanshu-ref.wav"),
        help="输出 wav 路径",
    )
    p.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    p.add_argument("--text", default=DEFAULT_TEXT)
    args = p.parse_args()
    asyncio.run(_main(Path(args.out), args.voice, args.text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
