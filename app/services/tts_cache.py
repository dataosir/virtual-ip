"""TTS 分段音频缓存：原子写入、按配置上限/TTL 清理，命中后直接复用 mp3。"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from app import config as app_config

logger = logging.getLogger(__name__)

_CACHE_VERSION = "v1"
_PRUNE_EVERY_STORES = 100
_PRUNE_MIN_INTERVAL_SECONDS = 600.0
_prune_lock = threading.Lock()
_store_count = 0
_last_prune_at = 0.0


def enabled() -> bool:
    return bool(getattr(app_config, "TTS_CACHE_ENABLED", True))


def cache_dir() -> Path:
    return Path(app_config.TTS_CACHE_DIR)


def _voice_ref_fingerprint(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        resolved = path.resolve()
        stat = resolved.stat()
        return f"{resolved}:{stat.st_size}:{stat.st_mtime_ns}"
    except OSError:
        return str(path)


def provider_cache_options(provider: str) -> dict[str, Any]:
    """纳入会影响音频结果的非请求级配置（模型/语言/采样率/默认参考声）。"""
    name = (provider or "").strip().lower()
    if name == "qwen":
        return {
            "model": getattr(app_config, "QWEN_TTS_MODEL", ""),
            "language": getattr(app_config, "QWEN_TTS_LANGUAGE", ""),
            "default_voice": getattr(app_config, "QWEN_TTS_VOICE", ""),
        }
    if name == "cosyvoice":
        return {
            "endpoint": getattr(app_config, "COSYVOICE_ENDPOINT", ""),
            "sample_rate": getattr(app_config, "COSYVOICE_SAMPLE_RATE", ""),
            "default_ref": getattr(app_config, "COSYVOICE_REF_WAV", ""),
            "default_instruct": getattr(app_config, "COSYVOICE_INSTRUCT", ""),
        }
    return {}


def build_cache_key(
    *,
    provider: str,
    text: str,
    voice: str = "",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    instruct: str = "",
    voice_ref: Path | None = None,
    index: int = 0,
    jitter: bool = True,
    options: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "v": _CACHE_VERSION,
        "provider": (provider or "").strip().lower(),
        "text": text,
        "voice": voice,
        "rate": rate,
        "pitch": pitch,
        "instruct": instruct,
        "voice_ref": _voice_ref_fingerprint(voice_ref),
        "options": options or {},
    }
    # edge 的 rate/pitch 微起伏依赖段序号；关掉 jitter 或其它引擎不参与 key。
    if jitter and payload["provider"] == "edge":
        payload["index"] = int(index)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _cache_path(key: str) -> Path:
    return cache_dir() / f"{key}.mp3"


def lookup(key: str) -> Path | None:
    if not enabled():
        return None
    path = _cache_path(key)
    try:
        if not path.is_file():
            return None
        if path.stat().st_size <= 0:
            path.unlink(missing_ok=True)
            return None
        # 命中刷新 mtime，使 TTL/容量淘汰遵循最近使用
        os.utime(path, None)
        return path
    except OSError:
        return None


def restore(key: str, dest: Path) -> bool:
    """把缓存片段恢复到 dest；缓存不可用/损坏时返回 False 让调用方重新合成。"""
    cached = lookup(key)
    if cached is None:
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, dest)
        return dest.is_file() and dest.stat().st_size > 0
    except OSError:
        try:
            cached.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def store(key: str, src: Path) -> Path | None:
    """原子写入缓存（先写同目录临时文件再 replace）。"""
    if not enabled():
        return None
    src_path = Path(src)
    if not src_path.is_file():
        return None
    directory = cache_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.debug("TTS 缓存目录不可创建: %s", directory, exc_info=True)
        return None
    dest = _cache_path(key)
    temp_name = ""
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=".tmp-", suffix=".mp3", dir=directory
        )
        os.close(fd)
        shutil.copyfile(src_path, temp_name)
        os.replace(temp_name, dest)
    except OSError:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass
        logger.debug("TTS 缓存写入失败: %s", dest, exc_info=True)
        return None
    _maybe_prune()
    return dest


def prune_cache(
    *,
    max_bytes: int | None = None,
    ttl_days: float | None = None,
) -> dict[str, int]:
    directory = cache_dir()
    if not directory.is_dir():
        return {"removed": 0, "remaining": 0, "bytes": 0}
    if max_bytes is None:
        max_mb = max(0, int(getattr(app_config, "TTS_CACHE_MAX_MB", 0)))
        max_bytes = max_mb * 1024 * 1024
    if ttl_days is None:
        ttl_days = float(getattr(app_config, "TTS_CACHE_TTL_DAYS", 0))
    ttl_seconds = max(0.0, ttl_days * 86400.0)
    now = time.time()
    entries: list[tuple[float, Path, int]] = []
    removed = 0
    total = 0
    for item in directory.iterdir():
        if not item.is_file() or item.name.startswith(".tmp-"):
            continue
        if item.suffix.lower() not in {".mp3", ".wav"}:
            continue
        try:
            stat = item.stat()
        except OSError:
            continue
        if ttl_seconds > 0 and now - stat.st_mtime > ttl_seconds:
            try:
                item.unlink()
                removed += 1
            except OSError:
                pass
            continue
        entries.append((stat.st_mtime, item, stat.st_size))
        total += stat.st_size
    if max_bytes > 0 and total > max_bytes:
        entries.sort(key=lambda entry: entry[0])
        for _mtime, item, size in entries:
            if total <= max_bytes:
                break
            try:
                item.unlink()
                total -= size
                removed += 1
            except OSError:
                pass
    return {"removed": removed, "remaining": len(entries), "bytes": max(0, total)}


def _maybe_prune() -> None:
    global _store_count, _last_prune_at
    now = time.monotonic()
    with _prune_lock:
        _store_count += 1
        should = _store_count % _PRUNE_EVERY_STORES == 0 or (
            _last_prune_at > 0 and now - _last_prune_at >= _PRUNE_MIN_INTERVAL_SECONDS
        )
        if not should:
            return
        _last_prune_at = now
    try:
        result = prune_cache()
        if result.get("removed"):
            logger.info(
                "TTS cache pruned removed=%s remaining=%s bytes=%s",
                result["removed"],
                result["remaining"],
                result["bytes"],
            )
    except OSError:
        logger.debug("TTS 缓存清理失败", exc_info=True)


def reset_prune_state() -> None:
    global _store_count, _last_prune_at
    with _prune_lock:
        _store_count = 0
        _last_prune_at = 0.0
