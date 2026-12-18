"""自适应 TTS 段并发：AIMD 风格限制器 + 跨章节记住各引擎推荐并发。"""

from __future__ import annotations

import asyncio
import threading
import time
from contextlib import asynccontextmanager
from typing import Callable

from app import config as app_config

_STATE_LOCK = threading.Lock()
_RECOMMENDED: dict[str, int] = {}


def _clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))


def concurrency_bounds() -> tuple[int, int, int]:
    """返回 (初始, 最小, 最大)，运行时读取配置以支持测试/热更新。"""
    initial = max(1, min(16, int(getattr(app_config, "TTS_SEGMENT_CONCURRENCY", 3))))
    minimum = max(
        1,
        min(initial, int(getattr(app_config, "TTS_SEGMENT_CONCURRENCY_MIN", 1))),
    )
    maximum = max(
        initial,
        min(16, int(getattr(app_config, "TTS_SEGMENT_CONCURRENCY_MAX", 8))),
    )
    return initial, minimum, maximum


def recommended_limit(provider: str) -> int:
    initial, minimum, maximum = concurrency_bounds()
    with _STATE_LOCK:
        saved = _RECOMMENDED.get(provider)
    if saved is None:
        return initial
    return _clamp(saved, minimum, maximum)


def remember_limit(provider: str, limit: int) -> None:
    _initial, minimum, maximum = concurrency_bounds()
    with _STATE_LOCK:
        _RECOMMENDED[provider] = _clamp(int(limit), minimum, maximum)


def reset_recommendations() -> None:
    with _STATE_LOCK:
        _RECOMMENDED.clear()


class AdaptiveConcurrency:
    """小型异步并发限制器：成功阶梯加一、失败减半，可关闭自适应保持固定并发。"""

    def __init__(
        self,
        *,
        initial: int,
        minimum: int = 1,
        maximum: int | None = None,
        adaptive: bool = True,
        slow_seconds: float = 8.0,
        on_change: Callable[[int], None] | None = None,
    ) -> None:
        self.minimum = max(1, int(minimum))
        self.maximum = max(self.minimum, int(maximum if maximum is not None else initial))
        self.limit = _clamp(int(initial), self.minimum, self.maximum)
        self.adaptive = adaptive
        self.slow_seconds = max(0.0, float(slow_seconds))
        self._on_change = on_change
        self._in_flight = 0
        self._success_streak = 0
        self._cond: asyncio.Condition | None = None
        self.peak = self.limit

    def _condition(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    def _set_limit(self, limit: int) -> None:
        value = _clamp(limit, self.minimum, self.maximum)
        if value != self.limit:
            self.limit = value
            self.peak = max(self.peak, value)
            if self._on_change is not None:
                self._on_change(value)

    async def _acquire(self) -> None:
        cond = self._condition()
        async with cond:
            await cond.wait_for(lambda: self._in_flight < self.limit)
            self._in_flight += 1

    async def _finish(
        self,
        *,
        outcome: str,
        latency: float,
    ) -> None:
        cond = self._condition()
        async with cond:
            self._in_flight = max(0, self._in_flight - 1)
            if outcome == "failed" and self.adaptive:
                self._success_streak = 0
                self._set_limit(self.limit // 2)
            elif outcome == "ok" and self.adaptive:
                if latency <= self.slow_seconds:
                    self._success_streak += 1
                    if (
                        self._success_streak >= max(2, self.limit)
                        and self.limit < self.maximum
                    ):
                        self._set_limit(self.limit + 1)
                        self._success_streak = 0
                else:
                    self._success_streak = 0
            cond.notify_all()

    @asynccontextmanager
    async def slot(self):
        await self._acquire()
        started = time.monotonic()
        try:
            yield
        except asyncio.CancelledError:
            await self._finish(outcome="cancelled", latency=0.0)
            raise
        except BaseException:
            await self._finish(
                outcome="failed", latency=time.monotonic() - started
            )
            raise
        else:
            await self._finish(
                outcome="ok", latency=time.monotonic() - started
            )
