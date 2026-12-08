.PHONY: test import

test:
	uv run python -m pytest -q

import:
	@test -n "$(DIR)" || (echo "usage: make import DIR=./receipts" && exit 2)
	uv run python -m colruyt_intel.cli import "$(DIR)"
