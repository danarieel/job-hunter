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
        ".envrc",
        ".secrets",
        ".aws/credentials",
        ".sessions/telegram.session",
        "exports/prod.sql",
        "credentials.json",
        "service-account-prod.json",
        "data/export.secret",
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



def test_hygiene_scan_finds_artifacts_removed_from_git_working_tree(tmp_path, monkeypatch):
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init")
    git("config", "user.name", "Synthetic Test")
    git("config", "user.email", "synthetic@example.test")
    (tmp_path / "README.md").write_text("synthetic", encoding="utf-8")
    git("add", "README.md")
    git("commit", "-m", "initial")

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "synthetic.sqlite").write_bytes(b"synthetic fixture only")
    git("add", "data/synthetic.sqlite")
    git("commit", "-m", "add synthetic artifact")
    (data_dir / "synthetic.sqlite").unlink()
    git("add", "-u")
    git("commit", "-m", "remove synthetic artifact")

    monkeypatch.chdir(tmp_path)
    assert hygiene.find_sensitive_paths() == ["data/synthetic.sqlite"]
