.PHONY: install dev test produce smoke reset

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

install:
	python3 -m venv $(VENV)
	$(PIP) install -r requirements.txt
	$(PIP) install -r requirements-dev.txt
	@test -f .env || cp .env.example .env

test:
	$(PYTHON) -m pytest tests/ -q

dev:
	$(VENV)/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8091

# 产出样例第 1 集（读书轨 → 导出包）
produce:
	$(PYTHON) -m app.cli produce \
		--ip demo-reader \
		--manuscript sample-content/ep01-gongban-duanwen.md

smoke: produce
	@test -f data/exports/demo-reader/ep01/episode.mp3
	@test -f data/exports/demo-reader/ep01/netease-upload.md
	@echo "OK: export package ready"

reset:
	rm -rf data/exports/*
	touch data/exports/.gitkeep
