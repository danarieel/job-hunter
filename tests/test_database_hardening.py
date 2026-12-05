"""Regression tests for SQLite migrations, backups, and notification leases."""
from __future__ import annotations

import sqlite3

import pytest

from modules.database import Database


def _vacancy(vacancy_id: str) -> dict[str, object]:
    return {
        "id": vacancy_id,
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Example Systems",
        "url": "https://hh.ru/vacancy/123",
        "description": "Synthetic Linux and Kubernetes role",
        "score": 8,
        "verdict": "Synthetic fit",
        "cover_letter": "",
    }


def test_legacy_database_migrates_without_losing_vacancies(tmp_path) -> None:
    database_path = tmp_path / "legacy.sqlite"
    connection = sqlite3.connect(database_path)
    connection.executescript(
        """
        CREATE TABLE vacancies (
            id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            employer TEXT NOT NULL,
            url TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            score INTEGER,
            verdict TEXT,
            cover_letter TEXT,
            status TEXT NOT NULL DEFAULT 'new',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    connection.execute(
        """INSERT INTO vacancies
           (id, source, title, employer, url, description, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "hh:legacy-1",
            "hh",
            "Legacy SRE",
            "Legacy Corp",
            "https://hh.ru/vacancy/legacy-1",
            "Existing history",
            "sent",
            "2026-01-01T00:00:00+00:00",
            "2026-01-01T00:00:00+00:00",
        ),
    )
    connection.commit()
    connection.close()

    database = Database(database_path)
    database.init()
    with sqlite3.connect(database_path) as migrated:
        columns = {
            row[1] for row in migrated.execute("PRAGMA table_info(vacancies)")
        }
        version = migrated.execute("PRAGMA user_version").fetchone()[0]
        row = migrated.execute(
            "SELECT id, title, status, notification_attempts FROM vacancies"
        ).fetchone()

    assert {"notification_claimed_at", "notification_attempts"} <= columns
    assert version == 1
    assert row == ("hh:legacy-1", "Legacy SRE", "sent", 0)


def test_notification_claim_is_exclusive_across_database_instances(tmp_path) -> None:
    database_path = tmp_path / "shared.sqlite"
    first = Database(database_path)
    second = Database(database_path)
    first.init()
    second.init()
    assert first.add_vacancy(_vacancy("hh:claim-1")) is True

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(first.claim_unnotified, 10)
        second_future = executor.submit(second.claim_unnotified, 10)
        first_claim = first_future.result()
        second_claim = second_future.result()

    assert len(first_claim) + len(second_claim) == 1
    claimant, other = (first, second) if first_claim else (second, first)
    assert claimant.release_notification_claim("hh:claim-1") is True
    claimed_again = other.claim_unnotified(limit=10)
    assert [row["id"] for row in claimed_again] == ["hh:claim-1"]
    assert other.mark_notification_sent("hh:claim-1") is True
    assert first.claim_unnotified(limit=10) == []


def test_expired_notification_claim_is_recovered(tmp_path) -> None:
    database = Database(tmp_path / "lease.sqlite")
    database.init()
    database.add_vacancy(_vacancy("hh:lease-1"))
    claimed = database.claim_unnotified(lease_seconds=300)
    assert len(claimed) == 1

    with database._connect() as connection:
        connection.execute(
            "UPDATE vacancies SET notification_claimed_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", "hh:lease-1"),
        )

    recovered = database.claim_unnotified(lease_seconds=1)
    assert [row["id"] for row in recovered] == ["hh:lease-1"]
    assert recovered[0]["notification_attempts"] == 2


def test_backup_is_consistent_private_and_non_overwriting(tmp_path) -> None:
    database = Database(tmp_path / "source.sqlite")
    database.init()
    database.add_vacancy(_vacancy("hh:backup-1"))
    backup_path = database.backup(tmp_path / "backups" / "snapshot.sqlite")

    with sqlite3.connect(backup_path) as backup:
        integrity = backup.execute("PRAGMA integrity_check").fetchone()[0]
        ids = backup.execute("SELECT id FROM vacancies").fetchall()

    assert integrity == "ok"
    assert ids == [("hh:backup-1",)]
    assert backup_path.stat().st_mode & 0o077 == 0

    restored = Database(backup_path)
    restored.init()
    assert restored.is_seen("hh:backup-1")

    with pytest.raises(FileExistsError):
        database.backup(backup_path)



def test_database_refuses_to_downgrade_a_newer_schema(tmp_path) -> None:
    database_path = tmp_path / "future.sqlite"
    database = Database(database_path)
    database.init()
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA user_version = 2")

    with pytest.raises(RuntimeError, match="newer than this application"):
        database.init()

    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
