.PHONY: install test lint check

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check .

check: lint test
