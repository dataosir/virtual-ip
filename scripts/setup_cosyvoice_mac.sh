#!/usr/bin/env bash
# 历史脚本：本机 Apple Silicon 已放弃 CosyVoice（过慢 + 占内存约 10G+）。
# 主路径用 edge；仅当 COSYVOICE_FORCE=1 且确有远程/实验需要时才继续。
# 用法: COSYVOICE_FORCE=1 bash scripts/setup_cosyvoice_mac.sh
set -euo pipefail

if [[ "${COSYVOICE_FORCE:-}" != "1" ]]; then
  echo "本机请勿安装 CosyVoice（过慢且占内存）。工厂主路径用 edge。" >&2
  echo "若必须实验：COSYVOICE_FORCE=1 bash scripts/setup_cosyvoice_mac.sh" >&2
  echo "远程 GPU 见 docs/tech/TTS_PROVIDERS.md" >&2
  exit 1
fi

VIP_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PARENT="$(cd "$VIP_ROOT/.." && pwd)"
COSY_DIR="${COSYVOICE_HOME:-$PARENT/CosyVoice-MPS}"
MODEL_ID="${COSYVOICE_MODEL_ID:-FunAudioLLM/Fun-CosyVoice3-0.5B-2512}"
MODEL_DIR="${COSY_DIR}/pretrained_models/Fun-CosyVoice3-0.5B"
PORT="${COSYVOICE_PORT:-50000}"
LEAN_REQ="$VIP_ROOT/scripts/requirements-cosyvoice-mac.txt"
export PYTHONUNBUFFERED=1

echo "==> CosyVoice 目录: $COSY_DIR"
echo "==> 模型: $MODEL_ID → $MODEL_DIR"
echo "==> 端口: $PORT"

if [[ ! -d "$COSY_DIR/.git" ]]; then
  echo "==> clone ZoneTwelve/CosyVoice-MPS（含 MPS）"
  git clone --recursive https://github.com/ZoneTwelve/CosyVoice-MPS.git "$COSY_DIR"
else
  echo "==> 已存在，跳过 clone"
  (cd "$COSY_DIR" && git submodule update --init --recursive || true)
fi

cd "$COSY_DIR"
if [[ ! -d .venv ]]; then
  python3.10 -m venv .venv 2>/dev/null || python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install -U pip wheel

echo "==> 安装 torch / torchaudio（走 pypi.org，避开慢/卡的镜像）"
# 阿里云等镜像拉 60MB+ wheel 常极慢；Mac ARM 用官方源更稳
pip install --default-timeout=120 \
  -i https://pypi.org/simple \
  "torch==2.3.1" "torchaudio==2.3.1"

echo "==> 安装 sidecar 精简依赖（无 gradio；强制 pypi.org，避开慢镜像）"
# setuptools>=82 去掉 pkg_resources，openai-whisper 旧包会挂；钉 70 + no-build-isolation
pip install --default-timeout=120 -i https://pypi.org/simple 'setuptools==70.3.0' wheel
pip install --default-timeout=120 -i https://pypi.org/simple -r "$LEAN_REQ"
pip install --default-timeout=120 -i https://pypi.org/simple --no-build-isolation 'openai-whisper==20231117' || true

echo "==> 补装 modelscope fastapi 常用件"
pip install --default-timeout=120 -i https://pypi.org/simple \
  "modelscope>=1.20.0" fastapi uvicorn python-multipart || true

if [[ ! -f "$MODEL_DIR/cosyvoice.yaml" && ! -f "$MODEL_DIR/cosyvoice3.yaml" && ! -d "$MODEL_DIR" ]]; then
  mkdir -p "$(dirname "$MODEL_DIR")"
fi

# 粗判：目录非空且有权重/配置
if [[ -d "$MODEL_DIR" ]] && find "$MODEL_DIR" -type f 2>/dev/null | head -1 | grep -q .; then
  echo "==> 模型目录已有文件，跳过下载"
else
  echo "==> 下载模型（体积大，需等待）"
  python - <<PY
from modelscope import snapshot_download
snapshot_download("$MODEL_ID", local_dir="$MODEL_DIR")
print("model ok", "$MODEL_DIR")
PY
fi

echo ""
echo "启动 sidecar（另开终端或后台）:"
echo "  cd $COSY_DIR"
echo "  source .venv/bin/activate"
echo "  export PYTORCH_ENABLE_MPS_FALLBACK=1"
echo "  python runtime/python/fastapi/server.py --port $PORT --model_dir $MODEL_DIR"
echo ""
echo "然后在 VIP:"
echo "  TTS_PROVIDER=cosyvoice"
echo "  TTS_FALLBACK=edge"
echo "  COSYVOICE_URL=http://127.0.0.1:$PORT"
echo "  COSYVOICE_REF_WAV=assets/voices/yanshu-ref.wav"
echo "  make seed-voice && make cosyvoice-smoke"
echo "DONE: CosyVoice setup finished"
