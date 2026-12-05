#!/usr/bin/env python3
"""Compatibility entry point for the src-layout application."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

SPEC = importlib.util.spec_from_file_location("_job_hunter_main", SRC / "main.py")
if SPEC is None or SPEC.loader is None:
    raise ImportError("Unable to load the Job Hunter application entry point")

MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

if __name__ == "__main__":
    MODULE.cli()
else:
    sys.modules[__name__] = MODULE
