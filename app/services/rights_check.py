from __future__ import annotations

from dataclasses import dataclass

from app.config import ALLOWED_RIGHTS, BLOCKED_RIGHTS
from app.models.domain import Manuscript, RightsInfo


@dataclass
class RightsVerdict:
    ok: bool
    reason: str


def check_rights(manuscript: Manuscript) -> RightsVerdict:
    return check_rights_info(manuscript.rights)


def check_rights_info(rights: RightsInfo) -> RightsVerdict:
    kind = (rights.kind or "unknown").strip().lower()

    if kind in BLOCKED_RIGHTS or kind == "unauthorized":
        return RightsVerdict(
            ok=False,
            reason=(
                f"文本权利 kind={kind!r} 不允许产出。"
                "请使用 original / public_domain / licensed，并填写 source。"
            ),
        )

    if kind not in ALLOWED_RIGHTS:
        return RightsVerdict(ok=False, reason=f"未知权利类型: {kind!r}")

    if kind == "public_domain" and not rights.source.strip():
        return RightsVerdict(
            ok=False,
            reason="public_domain 必须填写 rights.source（书名/版本/公版依据），避免误用仍有版权的译本。",
        )

    if kind == "licensed" and not (rights.license_ref.strip() or rights.source.strip()):
        return RightsVerdict(
            ok=False,
            reason="licensed 必须填写 license_ref 或 source（授权合同/授权方）。",
        )

    if kind == "original" and not rights.source.strip():
        # soft: allow but prefer source
        pass

    return RightsVerdict(ok=True, reason="ok")
