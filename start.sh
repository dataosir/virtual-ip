#!/usr/bin/env bash
# 一键启动工厂页：双击「一键启动.command」或在终端执行 ./start.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

PORT="${PORT:-8091}"
HOST="${HOST:-127.0.0.1}"
URL="http://${HOST}:${PORT}/"

red() { printf '\033[31m%s\033[0m\n' "$*"; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[33m%s\033[0m\n' "$*"; }

need_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    red "缺少命令：$1"
    return 1
  fi
}

pick_python() {
  if [[ -n "${VIP_PYTHON:-}" ]] && command -v "$VIP_PYTHON" >/dev/null 2>&1; then
    echo "$VIP_PYTHON"
    return
  fi
  for c in python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null 2>&1; then
      echo "$c"
      return
    fi
  done
  return 1
}

echo ""
echo "========================================"
echo "  virtual-ip 一键启动"
echo "========================================"
echo ""

if ! PY="$(pick_python)"; then
  red "未找到 Python 3。请先安装："
  echo "  Mac：https://www.python.org/downloads/ 或 brew install python"
  echo "  安装后重新运行本脚本。"
  exit 1
fi

"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  red "需要 Python 3.10+，当前：$("$PY" -V 2>&1)"
  exit 1
}
green "Python：$("$PY" -V 2>&1)"

if ! command -v ffmpeg >/dev/null 2>&1; then
  yellow "未检测到 ffmpeg：仍可启动，但停顿/气口/环境音会降级。"
  yellow "Mac 建议：brew install ffmpeg"
  echo ""
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  green "已创建 .env（可按需修改）"
fi

if [[ ! -d .venv ]]; then
  echo "正在创建虚拟环境…"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo "正在检查依赖…"
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt
green "依赖就绪"

mkdir -p data/exports data/uploads

if command -v lsof >/dev/null 2>&1; then
  if lsof -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    yellow "端口 $PORT 已被占用。若已是本服务，请直接打开：$URL"
    yellow "或先结束旧进程后再启动。"
    if [[ "${VIP_OPEN_BROWSER:-1}" != "0" ]]; then
      if command -v open >/dev/null 2>&1; then
        open "$URL" || true
      elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$URL" || true
      fi
    fi
    exit 1
  fi
fi

# 后台等健康检查通过后打开浏览器
if [[ "${VIP_OPEN_BROWSER:-1}" != "0" ]]; then
  (
    for _ in $(seq 1 60); do
      if curl -fsS --max-time 1 "$URL/api/health" >/dev/null 2>&1; then
        if command -v open >/dev/null 2>&1; then
          open "$URL" || true
        elif command -v xdg-open >/dev/null 2>&1; then
          xdg-open "$URL" || true
        fi
        exit 0
      fi
      sleep 0.5
    done
  ) &
fi

echo ""
green "启动后浏览器会自动打开：$URL"
echo "接口文档：$URL""docs"
echo "停止服务：在本窗口按 Ctrl+C"
echo ""

exec python -m uvicorn app.main:app --host "$HOST" --port "$PORT"
