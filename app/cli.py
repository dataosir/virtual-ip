from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.config import BASE_DIR
from app.services.pipeline import PipelineError, produce_episode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="virtual-ip", description="虚拟 IP 内容管线 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    produce = sub.add_parser("produce", help="产出一集读书节目导出包")
    produce.add_argument("--ip", required=True, help="IP id（ips/<id>.yaml）")
    produce.add_argument("--manuscript", required=True, help="文稿 Markdown 路径")
    produce.add_argument(
        "--tts",
        default=None,
        help="覆盖 TTS_PROVIDER：edge | mock",
    )

    args = parser.parse_args(argv)

    if args.cmd == "produce":
        path = Path(args.manuscript)
        if not path.is_absolute():
            path = BASE_DIR / path
        try:
            package = produce_episode(
                ip_id=args.ip,
                manuscript_path=path,
                tts_provider=args.tts,
            )
        except (PipelineError, FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"OK ip={package.ip_id} episode={package.episode_id}")
        print(f"  audio:  {package.audio_path}")
        print(f"  guide:  {package.upload_guide_path}")
        print(f"  export: {package.export_dir}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
