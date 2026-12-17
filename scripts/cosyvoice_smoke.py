#!/usr/bin/env python3
"""探测 CosyVoice sidecar：health + 一句 instruct2 合成。

用法:
  PYTHONPATH=. python scripts/cosyvoice_smoke.py
  COSYVOICE_URL=http://127.0.0.1:50000 python scripts/cosyvoice_smoke.py
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def main() -> int:
    from app.config import COSYVOICE_INSTRUCT, COSYVOICE_REF_WAV, COSYVOICE_URL
    from app.services.tts_providers.cosyvoice import CosyVoiceProvider, probe_reachable
    from app.services.tts_providers.base import SynthesizeRequest

    p = argparse.ArgumentParser()
    p.add_argument("--url", default=COSYVOICE_URL or "http://127.0.0.1:50000")
    p.add_argument(
        "--ref",
        default=COSYVOICE_REF_WAV or str(ROOT / "assets/voices/yanshu-ref.wav"),
    )
    p.add_argument(
        "--out",
        default=str(ROOT / "data/exports/_smoke/cosyvoice-smoke.wav"),
    )
    p.add_argument("--text", default="雨停之后，巷口的石板还亮着。你不必急着赶路。")
    args = p.parse_args()

    import app.services.tts_providers.cosyvoice as cv_mod

    cv_mod.COSYVOICE_URL = args.url.rstrip("/")
    cv_mod.COSYVOICE_REF_WAV = args.ref

    ref = Path(args.ref)
    if not ref.is_file():
        print(f"FAIL: 缺少参考干声 {ref}（先 make seed-voice）")
        return 1
    if not probe_reachable():
        print(f"FAIL: CosyVoice 不可达 {args.url}（先起 sidecar，见 scripts/setup_cosyvoice_mac.sh）")
        return 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    eng = CosyVoiceProvider()
    path = await eng.synthesize(
        SynthesizeRequest(
            text=args.text,
            out_path=out,
            instruct=COSYVOICE_INSTRUCT or "像老朋友温柔缓慢地念",
            voice_ref=ref,
        )
    )
    print(f"OK: {path} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
