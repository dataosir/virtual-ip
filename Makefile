.PHONY: install install-mcp dev test produce first list guide smoke reset seed-voice setup-cosyvoice cosyvoice-smoke docker-up docker-down docker-logs docker-build

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
# 兼容 Docker Compose V2 插件与旧版 docker-compose 二进制
COMPOSE := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

install:
	python3 -m venv $(VENV)
	$(PIP) install -r requirements.txt
	$(PIP) install -r requirements-dev.txt
	@test -f .env || cp .env.example .env
	@echo ""
	@echo "安装完成。下一步：make first   （产出第一条样例音频）"
	@echo "或：      make guide  （看 3 分钟说明）"
	@echo "或：      make dev    （打开网页引导台）"

install-mcp:
	$(PIP) install -r requirements-mcp.txt

test:
	$(PYTHON) -m pytest tests/ -q

dev:
	@echo "引导台: http://127.0.0.1:8091/"
	@echo "接口文档: http://127.0.0.1:8091/docs"
	$(VENV)/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8091

# Docker 一键跑（详见 docs/guides/DOCKER.md；需 Docker Desktop 已启动）
docker-build:
	$(COMPOSE) build

docker-up:
	@test -f .env || cp .env.example .env
	$(COMPOSE) up -d --build
	@echo ""
	@echo "已启动 → http://127.0.0.1:8091/   文档 → http://127.0.0.1:8091/docs"
	@echo "日志：make docker-logs   停止：make docker-down"

docker-logs:
	$(COMPOSE) logs -f virtual-ip

docker-down:
	$(COMPOSE) down

guide:
	$(PYTHON) -m app.cli guide

# 一键产出样例第 1 集（业务上的「第一条音频」）
first:
	$(PYTHON) -m app.cli first

# CosyVoice 临时参考干声（edge 种子；正式请换授权录制）
seed-voice:
	$(PYTHON) scripts/seed_voice_ref.py

# Apple Silicon：克隆 MPS fork + 装依赖 + 下模型（旁路目录，不进 VIP）
# 本机 Mac 不推荐（慢+占内存）；仅文档遗留，默认请用 edge
setup-cosyvoice:
	@echo "本机请勿安装 CosyVoice（过慢且占内存）。主路径用 edge。" >&2
	@echo "远程 GPU 时见 docs/tech/TTS_PROVIDERS.md" >&2
	@exit 1

cosyvoice-smoke:
	@echo "本机 CosyVoice 已放弃；请用工厂页试听 / edge 合成。" >&2
	@exit 1

# 同 first（兼容旧习惯）
produce:
	$(PYTHON) -m app.cli produce \
		--ip demo-reader \
		--manuscript sample-content/ep01-gongban-duanwen.md

list:
	$(PYTHON) -m app.cli list --ip demo-reader

smoke: first
	@test -n "$$(ls data/exports/demo-reader/ep01/*.{mp3,wav} 2>/dev/null)"
	@test -f data/exports/demo-reader/ep01/upload-guide.md -o -f data/exports/demo-reader/ep01/netease-upload.md
	@test -f data/exports/demo-reader/ep01/status.json
	@echo "OK: export package ready"

reset:
	rm -rf data/exports/*
	touch data/exports/.gitkeep
