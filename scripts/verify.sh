#!/usr/bin/env bash
set -euo pipefail

python -m compileall -q src tests
ruff check .
python -m pytest -q
python scripts/check_repository_hygiene.py
pip-audit -r requirements-dev.txt
