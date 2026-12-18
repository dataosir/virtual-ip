from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.models.domain import EpisodePackage, IpProfile, Manuscript
from app.services.fs_utils import atomic_write_bytes, atomic_write_text
from app.services.prosody import strip_pause_markers

# 人工上架渠道（不自动登录；清单提示用）
UPLOAD_CHANNELS: tuple[dict[str, str], ...] = (
    {
        "id": "netease",
        "label": "网易云播客",
        "console_hint": "网易云创作者中心 / 声音主播",
    },
    {
        "id": "xiaoyuzhou",
        "label": "小宇宙",
        "console_hint": "小宇宙工作室 / 播客管理",
    },
)


def write_export_package(
    *,
    export_dir: Path,
    ip: IpProfile,
    manuscript: Manuscript,
    audio_path: Path,
    disclosure: str,
    spoken_script: str,
    voice_id: str | None = None,
) -> EpisodePackage:
    export_dir.mkdir(parents=True, exist_ok=True)

    # 按源文稿文件名命名（stem + 实际音频后缀），便于上传其它平台
    stem = manuscript.path.stem if manuscript.path else manuscript.episode_id
    stem = Path(stem).name  # 防止路径穿越
    suffix = audio_path.suffix.lower() or ".mp3"
    final_audio = export_dir / f"{stem}{suffix}"
    if audio_path.resolve() != final_audio.resolve():
        atomic_write_bytes(final_audio, audio_path.read_bytes())
        if audio_path.parent == export_dir and audio_path.name != final_audio.name:
            audio_path.unlink(missing_ok=True)

    # 人读口播稿去掉 [pause:N]；机器标记保留在 meta
    readable = strip_pause_markers(spoken_script)
    script_path = export_dir / "spoken-script.txt"
    atomic_write_text(script_path, readable + "\n")

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ip": {
            "id": ip.id,
            "display_name": ip.display_name,
            "persona": ip.persona,
            "voice_scheme": ip.voice_scheme,
            "voice_id": voice_id or ip.voice_id,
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
        "prosody": {
            "spoken_script_enriched": spoken_script,
            "note": "edge-tts 无 SSML break；停顿靠切段+静音；长停顿可混自有气口（PROSODY T1）",
        },
        "distribution": {
            "channels": [c["id"] for c in UPLOAD_CHANNELS],
            "manual_upload_only": True,
        },
        "audio_file": final_audio.name,
    }
    meta_path = export_dir / "meta.json"
    atomic_write_text(
        meta_path,
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
    )

    guide_text = build_upload_guide(ip, manuscript, disclosure, final_audio.name)
    # 主清单
    guide_path = export_dir / "upload-guide.md"
    atomic_write_text(guide_path, guide_text)
    # 兼容旧路径 / smoke / 既有文档引用
    atomic_write_text(export_dir / "netease-upload.md", guide_text)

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
        voice_id=voice_id or ip.voice_id,
    )


def build_upload_guide(
    ip: IpProfile, manuscript: Manuscript, disclosure: str, audio_name: str
) -> str:
    taboos = (
        "\n".join("- " + t for t in ip.taboos) if ip.taboos else "- （未配置）"
    )
    persona = ip.persona[:80] + ("…" if len(ip.persona) > 80 else "")
    rights_line = (
        f"{manuscript.rights.kind} — "
        f"{manuscript.rights.source or manuscript.rights.note or '见 meta.json'}"
    )
    return f"""# 多渠道上传清单 — {ip.display_name} / {manuscript.title}

> 自动生成；**不上自动登录**。平台规则以各站创作者中心为准。  
> 音频文件名：`{audio_name}`（与源文稿同名，便于对账）。

## 共用文件

- 音频：`{audio_name}`（建议 ≥320kbps MP3）
- 元数据：`meta.json`
- 口播全文：`spoken-script.txt`

简介（各平台粘贴时**必须**含 AI 标识），可参考：

```
{disclosure}
文本权利：{rights_line}
人设：{persona}
```

## 网易云播客

入口：{UPLOAD_CHANNELS[0]["console_hint"]}

1. 开通「声音主播」并完成实名。  
2. 新建播客：分类建议 **{manuscript.category_hint}**。  
3. 播客名可用 IP：`{ip.display_name}`；节目标题：`{manuscript.title}`。  
4. 粘贴上方简介（含 AI 标识）。  
5. 封面用自有 IP 视觉，勿用未授权图。  
6. **不要**未授权热歌 BGM；**不要**伪称真人亲读。  
7. 本阶段建议 **免费** 上架。  
8. 上架后把节目链接回写：`status → uploaded` + `platform_url`。

## 小宇宙

入口：{UPLOAD_CHANNELS[1]["console_hint"]}

1. 创建/登录工作室，新建或选择播客。  
2. 上传本集音频 `{audio_name}`。  
3. 标题：`{manuscript.title}`；简介同样粘贴 AI 标识与权利说明。  
4. 封面与分类按小宇宙规范自备（勿侵权）。  
5. 发布后如需回写系统，可将小宇宙单集链接写入 `platform_url`（或备注在 meta）。

## 禁忌（本 IP）

{taboos}

## 回写状态（任选一集主链接）

```bash
.venv/bin/python -m app.cli status \\
  --ip {ip.id} --episode {manuscript.episode_id} \\
  --to uploaded --platform-url 'https://你的节目链接'
```
"""
