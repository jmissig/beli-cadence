UV ?= uv
PREFIX ?= $(HOME)
BINDIR ?= $(PREFIX)/bin
RUN = $(UV) run --locked
VERSION = $(shell $(UV) version --short --offline)
WHEEL = dist/beli_cadence-$(VERSION)-py3-none-any.whl

.PHONY: build test lint check show-defaults install install-skill

build:
	$(UV) lock --check
	$(UV) build

test:
	$(RUN) pytest -q

lint:
	$(RUN) ruff check src tests scripts
	$(RUN) ruff format --check src tests scripts

check: lint test

show-defaults:
	@$(RUN) python -c 'import os; from beli_cadence.source import app_root; root=app_root(os.environ); print("App root:", root); print("Config:", root / "config.json")'
	@printf 'Executable: %s/beli-cadence\n' "$(BINDIR)"

install: build
	$(UV) export --locked --no-dev --no-emit-project --no-hashes -o dist/constraints.txt --quiet
	UV_TOOL_BIN_DIR="$(BINDIR)" $(UV) tool install --reinstall-package beli-cadence \
		--constraints dist/constraints.txt "$(WHEEL)"

install-skill:
	@$(RUN) python scripts/install_skill.py
