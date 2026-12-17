#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -d .venv ]]; then
  make install
fi
echo ""
echo "virtual-ip 引导台启动后请打开："
echo "  http://127.0.0.1:8091/        ← 一键出样例音频 / 试听"
echo "  http://127.0.0.1:8091/docs    ← 接口文档"
echo "终端指南：make guide   |  一键出音频：make first"
echo ""
exec .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8091
