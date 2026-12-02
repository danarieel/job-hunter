.PHONY: install test lint check

install:
	pip install -r requirements.txt

test:
	pytest

lint:
	ruff check .

check: lint test
