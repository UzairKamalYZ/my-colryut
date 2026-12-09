.PHONY: test import map patterns recompute crawl purge

test:
	uv run python -m pytest -q

import:
	@test -n "$(DIR)" || (echo "usage: make import DIR=./receipts" && exit 2)
	uv run python -m colruyt_intel.cli import "$(DIR)"

map:
	uv run python -m colruyt_intel.cli map

patterns:
	uv run python -m colruyt_intel.cli patterns

recompute:
	uv run python -m colruyt_intel.cli recompute

crawl:
	uv run python -m colruyt_intel.cli crawl --once

purge:
	uv run python -m colruyt_intel.cli purge
