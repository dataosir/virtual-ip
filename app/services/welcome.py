"""业务向使用引导文案（CLI / 启动页共用）。"""

from __future__ import annotations

GUIDE_TEXT = """
══════════════════════════════════════════════════
  virtual-ip · 3 分钟上手（读书虚拟 IP → 音频包）
══════════════════════════════════════════════════

【这是干什么的】
  把「人设 + 已切好的合规文稿」变成可试听、可下载的朗读音频，
  再按清单手工上传网易云等平台。不会自动登录平台，不切章，不克隆声纹。

【现在怎么进】
  1) 工厂页（推荐）  make dev  → http://127.0.0.1:8091/
     上传 .md/.txt → 看任务 → 试听/下载（文件名跟文稿走）
  2) 命令行样例      make first
  3) 接口文档        http://127.0.0.1:8091/docs

【3 分钟出第一条音频】
  make install          # 首次
  make first            # 样例「雨停之后」

  听：data/exports/demo-reader/ep01/ 下与文稿同名的音频
  或工厂页试听；上传看同目录 netease-upload.md

【批量（文稿请先自己切好）】
  .venv/bin/python -m app.cli produce-batch \\
    --ip demo-reader --dir your-chapters/ \\
    --rights-kind original --rights-source 自撰

  已有音频默认跳过（续跑）；--force 强制重做。

【听感】
  停顿 + 轻气口需本机 ffmpeg（brew install ffmpeg）。
  本机默认 edge 女声（晓晓 + 甜柔预设）；先工厂页「试听」再整段合成。
  勿在本机跑 CosyVoice（过慢且占内存）。远程 GPU sidecar 见 docs/tech/TTS_PROVIDERS.md

【详细说明】
  docs/guides/GETTING_STARTED.md
══════════════════════════════════════════════════
""".strip()


def print_guide() -> None:
    print(GUIDE_TEXT)
