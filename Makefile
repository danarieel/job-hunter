.PHONY: install install-dev compile test lint audit hygiene check

install:
	python -m pip install -r requirements.txt

install-dev:
	python -m pip install -r requirements-dev.txt

compile:
	python -m compileall -q src tests

test:
	python -m pytest -q

lint:
	ruff check .

audit:
	pip-audit -r requirements-dev.txt

hygiene:
	python scripts/check_repository_hygiene.py

check: compile lint test hygiene audit
