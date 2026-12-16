#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -d .venv ]]; then
  make install
fi
exec .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8091
