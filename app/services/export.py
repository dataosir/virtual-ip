from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.models.domain import EpisodePackage, IpProfile, Manuscript


def write_export_package(
    *,
    export_dir: Path,
    ip: IpProfile,
    manuscript: Manuscript,
    audio_path: Path,
    disclosure: str,
    spoken_script: str,
) -> EpisodePackage:
    export_dir.mkdir(parents=True, exist_ok=True)

    # 规范文件名，方便手工上传网易云
    final_audio = export_dir / f"episode{audio_path.suffix.lower()}"
    if audio_path.resolve() != final_audio.resolve():
        final_audio.write_bytes(audio_path.read_bytes())
        if audio_path.parent == export_dir and audio_path.name != final_audio.name:
            audio_path.unlink(missing_ok=True)

    script_path = export_dir / "spoken-script.txt"
    script_path.write_text(spoken_script, encoding="utf-8")

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ip": {
            "id": ip.id,
            "display_name": ip.display_name,
            "persona": ip.persona,
            "voice_scheme": ip.voice_scheme,
            "voice_id": ip.voice_id,
            "taboos": ip.taboos,
            "visual_anchor": ip.visual_anchor,
        },
        "episode": {
            "id": manuscript.episode_id,
            "title": manuscript.title,
            "category_hint": manuscript.category_hint,
            "rights": {
                "kind": manuscript.rights.kind,
                "source": manuscript.rights.source,
                "note": manuscript.rights.note,
                "license_ref": manuscript.rights.license_ref,
            },
        },
        "compliance": {
            "ai_disclosure": disclosure,
            "explicit_label_required": True,
            "claim_human_narration": False,
        },
        "audio_file": final_audio.name,
    }
    meta_path = export_dir / "meta.json"
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    guide_path = export_dir / "netease-upload.md"
    guide_path.write_text(
        _netease_guide(ip, manuscript, disclosure, final_audio.name),
        encoding="utf-8",
    )

    return EpisodePackage(
        ip_id=ip.id,
        episode_id=manuscript.episode_id,
        title=manuscript.title,
        export_dir=export_dir,
        audio_path=final_audio,
        meta_path=meta_path,
        upload_guide_path=guide_path,
        disclosure=disclosure,
        rights_kind=manuscript.rights.kind,
        voice_id=ip.voice_id,
    )


def _netease_guide(
    ip: IpProfile, manuscript: Manuscript, disclosure: str, audio_name: str
) -> str:
    return f"""# 网易云播客上传清单 — {ip.display_name} / {manuscript.title}

> 自动生成；平台规则以网易云创作者中心与《声音服务协议》为准。

## 文件

- 音频：`{audio_name}`（建议重新导出为 ≥320kbps MP3 再传）
- 元数据：`meta.json`
- 口播全文：`spoken-script.txt`

## 操作

1. 开通「声音主播」并完成实名。
2. 新建播客：分类建议 **{manuscript.category_hint}**。
3. 播客名称可用 IP：`{ip.display_name}`；节目标题：`{manuscript.title}`。
4. 简介必须含 AI 标识，例如：

```
{disclosure}
文本权利：{manuscript.rights.kind} — {manuscript.rights.source or manuscript.rights.note or "见 meta.json"}
人设：{ip.persona[:80]}{"…" if len(ip.persona) > 80 else ""}
```

5. 封面使用自有 IP 视觉，勿用未授权图片。
6. **不要**未授权热歌当 BGM；**不要**伪称真人亲读。
7. 本阶段建议 **免费** 上架；付费朗读需另审版权，勿抢跑。

## 禁忌（本 IP）

{chr(10).join("- " + t for t in ip.taboos) if ip.taboos else "- （未配置）"}
"""
