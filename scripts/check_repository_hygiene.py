"""Fail when private runtime data is tracked in the repository or its history."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import PurePosixPath


_SENSITIVE_SUFFIX = re.compile(
    r"(?i)(?:\.(?:sqlite3?|db)(?:[-.].*)?|"
    r"\.(?:dump(?:\.gz)?|backup|bak|session(?:[-.].*)?|pem|key|p12|pfx|secret|token)|"
    r"\.sql(?:\.gz)?$"
)
_SENSITIVE_BASENAMES = {"id_rsa", "id_ed25519", "credentials.json"}


def is_sensitive_path(path: str) -> bool:
    """Return whether a repository path looks like private runtime data."""
    normalized = path.replace("\\", "/")
    if normalized.startswith("./"):
        normalized = normalized[2:]
    basename = PurePosixPath(normalized).name.casefold()

    if normalized == ".env.example":
        return False
    if basename == ".env" or basename.startswith(".env.") or basename == ".envrc":
        return True
    if basename == ".secrets" or basename.startswith(".tg_session"):
        return True
    if basename in _SENSITIVE_BASENAMES or basename.startswith("service-account"):
        return True
    sensitive_directories = {
        ".aws",
        ".secrets",
        ".ssh",
        ".sessions",
        "backups",
        "dumps",
        "exports",
    }
    if any(part in sensitive_directories for part in PurePosixPath(normalized).parts):
        return True
    return _SENSITIVE_SUFFIX.search(basename) is not None


def _git_paths(command: list[str]) -> list[str]:
    """Return NUL-delimited paths emitted by Git."""
    result = subprocess.run(command, check=True, capture_output=True)
    return [item.decode("utf-8", errors="replace") for item in result.stdout.split(b"\0") if item]


def find_sensitive_paths() -> list[str]:
    """Scan both the index and reachable Git history without reading file contents."""
    tracked = _git_paths(["git", "ls-files", "-z"])
    history_result = subprocess.run(
        ["git", "rev-list", "--objects", "--all"],
        check=True,
        capture_output=True,
        text=True,
    )
    candidates = set(tracked)
    for entry in history_result.stdout.splitlines():
        _, separator, path = entry.partition(" ")
        if separator:
            candidates.add(path)

    return sorted(path for path in candidates if is_sensitive_path(path))


def main() -> int:
    """Run the repository hygiene check."""
    try:
        findings = find_sensitive_paths()
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Repository hygiene scan failed: {type(exc).__name__}", file=sys.stderr)
        return 2

    if findings:
        print("Private runtime artifacts found in Git:")
        for path in findings:
            print(f" - {path}")
        return 1

    print("Repository hygiene check passed: no private runtime artifacts in Git paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
