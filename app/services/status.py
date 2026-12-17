from __future__ import annotations

from urllib.parse import urlparse

from app.models.domain import EpisodeStatus

# 合法迁移边（produce 落库一律写成 produced，不走本表）
ALLOWED_TRANSITIONS: dict[EpisodeStatus, frozenset[EpisodeStatus]] = {
    "draft": frozenset({"produced"}),
    "produced": frozenset({"previewed", "rejected"}),
    "previewed": frozenset({"ready_to_upload", "rejected", "produced"}),
    "ready_to_upload": frozenset({"uploaded", "rejected", "previewed"}),
    "uploaded": frozenset(),
    "rejected": frozenset({"produced"}),
}


class StatusError(ValueError):
    """状态迁移非法或缺少必填字段。"""


def can_transition(current: EpisodeStatus, target: EpisodeStatus) -> bool:
    if current == target:
        return True
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def validate_platform_url(url: str) -> str:
    """校验并规范化 platform_url；须为 http(s) 且含主机名。"""
    raw = (url or "").strip()
    if not raw:
        raise StatusError("platform_url 不能为空")
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise StatusError("platform_url 须为 http(s):// 开头的完整链接")
    if " " in raw:
        raise StatusError("platform_url 不能含空格")
    return raw


def validate_transition(
    current: EpisodeStatus,
    target: EpisodeStatus,
    *,
    platform_url: str = "",
) -> None:
    if current == target:
        if target == "uploaded":
            validate_platform_url(platform_url)
        return

    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise StatusError(
            f"不允许从 {current!r} 迁移到 {target!r}；"
            f"允许: {sorted(allowed) or '无'}"
        )

    if target == "uploaded":
        validate_platform_url(platform_url)
