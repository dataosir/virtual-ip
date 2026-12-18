"""把已产出的节目/章节音频打包下载或合并为单个 MP3。"""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from app.services.book_import import book_detail
from app.store import job_store
from app.store.episode_store import list_episodes


class AudioBundleError(RuntimeError):
    """打包或合并音频失败。"""


JOB_FILTER_STATUSES: tuple[str, ...] = ("queued", "running", "succeeded", "failed")


def normalize_filter_status(status: str | None) -> str | None:
    value = (status or "").strip()
    if value and value not in JOB_FILTER_STATUSES:
        raise ValueError(f"未知任务状态: {value}")
    return value or None


def collect_audio_items(
    *,
    ip_id: str,
    book_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """按产出顺序返回有音频文件的节目列表，可按状态/书籍筛选。"""
    normalized_status = normalize_filter_status(status)
    items: list[dict[str, Any]] = []
    if book_id:
        detail = book_detail(ip_id, book_id)
        for ch in detail.get("chapters") or []:
            item_status = str(ch.get("status") or "succeeded")
            if normalized_status and item_status != normalized_status:
                continue
            episode_id = str(ch.get("episode_id") or "")
            raw = str(ch.get("audio_path") or "")
            if not raw:
                continue
            path = Path(raw)
            if not path.is_file():
                continue
            items.append(
                {
                    "ip_id": ip_id,
                    "episode_id": episode_id,
                    "title": str(ch.get("title") or episode_id),
                    "audio_path": str(path),
                    "filename": path.name,
                    "book_id": book_id,
                    "status": item_status,
                }
            )
        return items

    status_by_episode = job_store.latest_episode_statuses(ip_id)
    rows = list_episodes(ip_id=ip_id)
    rows.sort(
        key=lambda r: (
            str(r.get("created_at") or ""),
            str(r.get("episode_id") or ""),
        )
    )
    for row in rows:
        raw = row.get("audio_path") or ""
        if not raw:
            continue
        path = Path(raw)
        if not path.is_file():
            continue
        episode_id = str(row.get("episode_id") or "")
        item_status = status_by_episode.get(episode_id, "succeeded")
        if normalized_status and item_status != normalized_status:
            continue
        items.append(
            {
                "ip_id": ip_id,
                "episode_id": episode_id,
                "title": str(row.get("title") or episode_id),
                "audio_path": str(path),
                "filename": path.name,
                "book_id": "",
                "status": item_status,
            }
        )
    return items


def _unique_arcname(name: str, episode_id: str, used: set[str]) -> str:
    if name not in used:
        return name
    candidate = f"{episode_id or 'audio'}-{name}" if episode_id else name
    if candidate not in used:
        return candidate
    path = Path(name)
    index = 2
    while True:
        candidate = f"{path.stem}-{index}{path.suffix}"
        if candidate not in used:
            return candidate
        index += 1


def write_audio_zip(
    items: list[dict[str, Any]],
    out_path: Path,
    *,
    manifest: dict[str, Any] | None = None,
) -> Path:
    if not items:
        raise AudioBundleError("尚未产出任何音频")
    entries: list[dict[str, Any]] = []
    used: set[str] = set()
    try:
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in items:
                path = Path(item["audio_path"])
                if not path.is_file():
                    continue
                arcname = _unique_arcname(
                    str(item.get("filename") or path.name),
                    str(item.get("episode_id") or ""),
                    used,
                )
                used.add(arcname)
                zf.write(path, arcname=arcname)
                entries.append(
                    {
                        "episode_id": item.get("episode_id") or "",
                        "title": item.get("title") or "",
                        "file": arcname,
                        "bytes": path.stat().st_size,
                    }
                )
            if not entries:
                raise AudioBundleError("尚未产出任何音频")
            payload = {
                **(manifest or {}),
                "count": len(entries),
                "files": entries,
            }
            zf.writestr(
                "manifest.json",
                json.dumps(payload, ensure_ascii=False, indent=2),
            )
    except Exception:
        Path(out_path).unlink(missing_ok=True)
        raise
    return out_path


def merge_audio_files(items: list[dict[str, Any]], out_path: Path) -> Path:
    """用 ffmpeg 按顺序把多个音频合并成一个 MP3。"""
    if not items:
        raise AudioBundleError("尚未产出任何音频")
    source_paths = [Path(item["audio_path"]) for item in items]
    missing = [str(p) for p in source_paths if not p.is_file()]
    if missing:
        raise AudioBundleError(f"音频不存在: {missing[0]}")
    if len(source_paths) == 1 and source_paths[0].suffix.lower() == ".mp3":
        shutil.copyfile(source_paths[0], out_path)
        return out_path

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioBundleError("未检测到 ffmpeg，无法合并音频")

    n = len(source_paths)
    cmd: list[str] = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for path in source_paths:
        cmd.extend(["-i", str(path)])
    parts = [
        f"[{i}:a:0]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
        for i in range(n)
    ]
    concat_inputs = "".join(f"[a{i}]" for i in range(n))
    filter_str = (
        ";".join(parts) + f";{concat_inputs}concat=n={n}:v=0:a=1[outa]"
    )
    cmd.extend(
        [
            "-filter_complex",
            filter_str,
            "-map",
            "[outa]",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            "-ar",
            "44100",
            str(out_path),
        ]
    )
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3600,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        Path(out_path).unlink(missing_ok=True)
        raise AudioBundleError(f"ffmpeg 合并失败: {exc}") from exc
    if result.returncode != 0:
        Path(out_path).unlink(missing_ok=True)
        err = (result.stderr or result.stdout or "").strip()[-500:]
        raise AudioBundleError(f"ffmpeg 合并失败: {err or '未知错误'}")
    if not Path(out_path).is_file():
        raise AudioBundleError("ffmpeg 未生成输出文件")
    return out_path
