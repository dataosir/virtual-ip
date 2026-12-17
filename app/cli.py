from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.config import ALLOWED_RIGHTS, BASE_DIR
from app.models.domain import EPISODE_STATUSES, EpisodeStatus
from app.services.manuscript_loader import load_manuscript
from app.services.pipeline import PipelineError, produce_episode
from app.services.rights_check import check_rights
from app.services.status import StatusError
from app.services.welcome import print_guide
from app.store.episode_store import get_episode, list_episodes, update_status

DEMO_IP = "demo-reader"
DEMO_MANUSCRIPT = "sample-content/ep01-gongban-duanwen.md"


def _resolve(path_str: str) -> Path:
    path = Path(path_str)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def cmd_guide(_args: argparse.Namespace) -> int:
    print_guide()
    return 0


def cmd_first(args: argparse.Namespace) -> int:
    """一键产出样例第 1 集（业务上的「第一条音频」）。"""
    print("正在产出样例第 1 集：砚书 / 雨停之后 …")
    ns = argparse.Namespace(
        ip=DEMO_IP,
        manuscript=DEMO_MANUSCRIPT,
        tts=args.tts,
    )
    code = cmd_produce(ns)
    if code == 0:
        print()
        print("下一项：用系统播放器打开上面的 audio 路径，或 make dev 打开首页试听。")
        print("上传：打开同目录 netease-upload.md")
    return code


def cmd_produce(args: argparse.Namespace) -> int:
    path = _resolve(args.manuscript)
    try:
        package = produce_episode(
            ip_id=args.ip,
            manuscript_path=path,
            tts_provider=args.tts,
            voice_id=getattr(args, "voice", None),
            reading_style=getattr(args, "style", None),
            default_rights_kind=getattr(args, "rights_kind", None),
            default_rights_source=getattr(args, "rights_source", None),
        )
    except (PipelineError, FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"OK ip={package.ip_id} episode={package.episode_id} status=produced")
    print(f"  audio:  {package.audio_path}")
    print(f"  guide:  {package.upload_guide_path}")
    print(f"  export: {package.export_dir}")
    return 0


def cmd_produce_batch(args: argparse.Namespace) -> int:
    from app.services.batch import enqueue_batch
    from app.services.jobs import start_worker, stop_worker

    directory = _resolve(args.dir)
    start_worker()
    try:
        result = enqueue_batch(
            ip_id=args.ip,
            manuscript_dir=directory,
            tts_provider=args.tts,
            voice_id=args.voice,
            reading_style=args.style,
            force=args.force,
            default_rights_kind=args.rights_kind,
            default_rights_source=args.rights_source,
        )
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        stop_worker()
        return 1
    print(
        f"OK queued={result['queued_count']} skipped={result['skipped_count']} ip={args.ip}"
    )
    for item in result["queued"]:
        print(f"  + {item['job_id']} {Path(item['manuscript_path']).name}")
    for item in result["skipped"]:
        print(
            f"  - skip {Path(item['manuscript_path']).name} ({item.get('reason')})"
        )
    if result["queued_count"] and not args.no_wait:
        import time

        from app.store import job_store

        ids = [q["job_id"] for q in result["queued"]]
        deadline = time.time() + 3600
        rows: list = []
        while time.time() < deadline:
            rows = [job_store.get_job(i) for i in ids]
            if all(r and r["status"] in {"succeeded", "failed"} for r in rows):
                break
            time.sleep(0.5)
        for r in rows:
            if not r:
                continue
            print(
                f"  = {r['id'][:8]}… {r['status']} "
                f"{r.get('audio_path') or r.get('error')}"
            )
    elif result["queued_count"] and args.no_wait:
        print("已入队（--no-wait）；请保持 API 服务运行以消费任务")
    stop_worker()
    return 0


def cmd_import_book(args: argparse.Namespace) -> int:
    from app.services.book_import import BookImportError, enqueue_book, save_book
    from app.services.jobs import start_worker, stop_worker
    from app.store import job_store

    path = _resolve(args.file)
    if not path.is_file():
        print(f"ERROR: 文件不存在: {path}", file=sys.stderr)
        return 1
    try:
        meta = save_book(
            path.read_bytes(),
            path.name,
            ip_id=args.ip,
            rights_kind=args.rights_kind,
            rights_source=args.rights_source,
        )
    except (BookImportError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    book_id = meta["book_id"]
    print(
        f"OK book={book_id} title={meta['title']} "
        f"chapters={meta['chapter_count']} format={meta['source_format']}"
    )
    for ch in meta["chapters"]:
        print(f"  {ch['index']:03d} {ch['title']} ({ch['chars']}字)")
    print(f"  dir: {meta['book_dir']}")
    if args.split_only:
        return 0

    start_worker()
    try:
        try:
            batch = enqueue_book(
                ip_id=args.ip,
                book_id=book_id,
                tts_provider=args.tts,
                voice_id=args.voice,
                reading_style=args.style,
                force=args.force,
            )
        except (BookImportError, FileNotFoundError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(
            f"queued={batch['queued_count']} skipped={batch['skipped_count']} "
            f"book={book_id}"
        )
        for item in batch["skipped"]:
            print(f"  - skip {Path(item['manuscript_path']).name} ({item.get('reason')})")
        if not batch["queued_count"]:
            return 0
        if args.no_wait:
            print("已入队（--no-wait）；请保持 API 服务运行以消费任务")
            return 0

        ids = [q["job_id"] for q in batch["queued"]]
        deadline = time.time() + 6 * 3600
        rows: list = []
        while time.time() < deadline:
            rows = [job_store.get_job(i) for i in ids]
            if all(r and r["status"] in {"succeeded", "failed"} for r in rows):
                break
            time.sleep(0.5)
        failed = 0
        for r in rows:
            if not r:
                continue
            if r["status"] == "succeeded":
                print(f"  = {r['id'][:8]}… succeeded {r.get('audio_path')}")
            else:
                failed += 1
                print(
                    f"  = {r['id'][:8]}… {r['status']} {r.get('error')}",
                    file=sys.stderr,
                )
        return 1 if failed else 0
    finally:
        stop_worker()


def cmd_list(args: argparse.Namespace) -> int:
    rows = list_episodes(ip_id=args.ip, status=args.status)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print("(empty)")
        return 0
    for r in rows:
        print(
            f"{r['ip_id']}/{r['episode_id']}\t{r.get('status')}\t"
            f"{r['rights_kind']}\t{r['title']}"
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    row = get_episode(args.ip, args.episode)
    if row is None:
        print(f"ERROR: 未找到 {args.ip}/{args.episode}", file=sys.stderr)
        return 1
    print(json.dumps(row, ensure_ascii=False, indent=2))
    return 0


def cmd_rights_check(args: argparse.Namespace) -> int:
    path = _resolve(args.manuscript)
    try:
        manuscript = load_manuscript(path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    verdict = check_rights(manuscript)
    payload = {
        "ok": verdict.ok,
        "reason": verdict.reason,
        "episode_id": manuscript.episode_id,
        "title": manuscript.title,
        "rights_kind": manuscript.rights.kind,
        "source": manuscript.rights.source,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if verdict.ok else 1


def cmd_status(args: argparse.Namespace) -> int:
    target: EpisodeStatus = args.to
    try:
        row = update_status(
            args.ip,
            args.episode,
            target,
            platform_url=args.platform_url,
        )
    except LookupError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except StatusError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"OK {row['ip_id']}/{row['episode_id']} → {row['status']}"
        + (f" url={row['platform_url']}" if row.get("platform_url") else "")
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="virtual-ip",
        description="虚拟 IP 内容管线 CLI（不带参数时打印 3 分钟上手指南）",
    )
    sub = parser.add_subparsers(dest="cmd", required=False)

    guide = sub.add_parser("guide", help="打印 3 分钟上手指南（默认命令）")
    guide.set_defaults(func=cmd_guide)

    first = sub.add_parser("first", help="一键产出样例第 1 集音频（推荐新手）")
    first.add_argument("--tts", default=None, help="覆盖 TTS：edge | mock")
    first.set_defaults(func=cmd_first)

    produce = sub.add_parser("produce", help="产出一集读书节目导出包")
    produce.add_argument("--ip", required=True, help="IP id（ips/<id>.yaml）")
    produce.add_argument("--manuscript", required=True, help="文稿 Markdown 路径")
    produce.add_argument(
        "--tts",
        default=None,
        help="覆盖 TTS_PROVIDER：edge | cosyvoice | mock",
    )
    produce.add_argument("--voice", default=None, help="覆盖音色 id")
    produce.add_argument(
        "--style",
        default=None,
        help="朗读预设：warm_friend | literary | neutral（默认用 IP YAML）",
    )
    produce.add_argument("--rights-kind", default=None, help="无 front matter 时默认权利")
    produce.add_argument("--rights-source", default=None, help="无 front matter 时默认来源")
    produce.set_defaults(func=cmd_produce)

    batch = sub.add_parser("produce-batch", help="扫描目录批量入队（已切好的文稿）")
    batch.add_argument("--ip", required=True)
    batch.add_argument("--dir", required=True, help="文稿目录（一层 *.md/*.txt）")
    batch.add_argument("--tts", default=None)
    batch.add_argument("--voice", default=None)
    batch.add_argument(
        "--style",
        default=None,
        help="朗读预设：warm_friend | literary | neutral",
    )
    batch.add_argument("--force", action="store_true", help="已有音频也重新入队")
    batch.add_argument("--rights-kind", default=None)
    batch.add_argument("--rights-source", default=None)
    batch.add_argument(
        "--no-wait",
        action="store_true",
        help="只入队不等待（需另有 running 的 make dev worker）",
    )
    batch.set_defaults(func=cmd_produce_batch)

    book = sub.add_parser(
        "import-book", help="导入整本书：自动拆章并批量产出章节音频"
    )
    book.add_argument("--ip", required=True)
    book.add_argument(
        "--file", required=True, help="整本文件：TXT / Markdown / EPUB / DOCX"
    )
    book.add_argument(
        "--rights-kind",
        required=True,
        choices=sorted(ALLOWED_RIGHTS),
        help="权利声明：original / public_domain / licensed",
    )
    book.add_argument("--rights-source", default="整本导入")
    book.add_argument("--tts", default=None)
    book.add_argument("--voice", default=None)
    book.add_argument("--style", default=None)
    book.add_argument("--force", action="store_true", help="已有音频/任务也重新入队")
    book.add_argument(
        "--split-only", action="store_true", help="只拆章落盘，不入队合成"
    )
    book.add_argument(
        "--no-wait",
        action="store_true",
        help="只入队不等待（需另有 running 的 make dev worker）",
    )
    book.set_defaults(func=cmd_import_book)

    lst = sub.add_parser("list", help="列出已产出节目")
    lst.add_argument("--ip", default=None, help="按 IP 过滤")
    lst.add_argument(
        "--status",
        default=None,
        choices=list(EPISODE_STATUSES),
        help="按状态过滤",
    )
    lst.add_argument("--json", action="store_true", help="JSON 输出")
    lst.set_defaults(func=cmd_list)

    show = sub.add_parser("show", help="查看单集详情")
    show.add_argument("--ip", required=True)
    show.add_argument("--episode", required=True)
    show.set_defaults(func=cmd_show)

    rights = sub.add_parser("rights-check", help="只读预检文稿权利")
    rights.add_argument("--manuscript", required=True)
    rights.set_defaults(func=cmd_rights_check)

    st = sub.add_parser("status", help="迁移节目状态")
    st.add_argument("--ip", required=True)
    st.add_argument("--episode", required=True)
    st.add_argument(
        "--to",
        required=True,
        choices=list(EPISODE_STATUSES),
        help="目标状态",
    )
    st.add_argument(
        "--platform-url",
        default=None,
        help="uploaded 时必填的平台节目链接",
    )
    st.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        return cmd_guide(args)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
