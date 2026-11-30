.PHONY: setup ingest-sample generate validate eval package web test lint all

N ?= 500
SEED ?= 42
MODELS ?= gemini,gpt,claude,qwen
LIMIT ?= 100

setup:
	uv sync --all-extras
	uv run playwright install chromium
	uv run python scripts/fetch_fonts.py

ingest-sample:
	uv run lpi ingest --limit 200

generate:
	uv run lpi generate --count $(N) --seed $(SEED)

validate:
	uv run lpi validate

eval:
	uv run lpi eval --models $(MODELS) --limit $(LIMIT)

package:
	uv run lpi package

web:
	uv run uvicorn web.app:app --host 0.0.0.0 --port 8000 --reload

test:
	uv run pytest -q --cov=lpi

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy --strict lpi/schemas lpi/validate

all: setup generate validate package test
