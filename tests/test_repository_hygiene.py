"""Tests for repository path hygiene checks."""
from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "check_repository_hygiene.py"
SPEC = importlib.util.spec_from_file_location("check_repository_hygiene", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
hygiene = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hygiene)


def test_hygiene_scan_allows_sanitized_environment_template() -> None:
    assert hygiene.is_sensitive_path(".env.example") is False


def test_hygiene_scan_rejects_environment_secrets_and_runtime_artifacts() -> None:
    paths = [
        ".env",
        "configs/.env.production",
        "data/job_hunter.sqlite",
        "data/job_hunter.sqlite-wal",
        "backups/prod.dump.gz",
        "sessions/telegram.session",
        "secrets/id_ed25519",
    ]

    assert all(hygiene.is_sensitive_path(path) for path in paths)


def test_hygiene_scan_allows_source_and_test_files() -> None:
    paths = [
        "modules/database.py",
        "tests/test_database.py",
        "migrations/001_initial.sql",
        "README.md",
    ]

    assert all(not hygiene.is_sensitive_path(path) for path in paths)
