#!/usr/bin/env bash
set -euo pipefail

python -m compileall -q src tests
ruff check .
python -m pytest -q
pip-audit -r requirements.txt
