.PHONY: install install-dev test lint audit hygiene check

install:
	python -m pip install -r requirements.txt

install-dev:
	python -m pip install -r requirements-dev.txt

test:
	python -m pytest -q

lint:
	ruff check .

audit:
	pip-audit -r requirements-dev.txt

hygiene:
	python scripts/check_repository_hygiene.py

check: lint test hygiene audit
