"""Tests for the SQLite storage layer."""
import pytest

from modules.database import VALID_STATUSES, Database


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "test_job_hunter.sqlite"))
    d.init()
    return d


def test_init_creates_table(db):
    rows = db.get_unnotified()
    assert rows == []


def test_add_and_dedup(db):
    data = {
        "id": "hh_123",
        "source": "hh",
        "title": "DevOps Engineer",
        "employer": "Acme",
        "url": "https://hh.ru/vacancy/123",
        "description": "Linux, Docker",
        "score": 8,
        "verdict": "ok",
        "cover_letter": "letter",
    }
    assert db.add_vacancy(data) is True
    # Duplicate must not be added again
    assert db.add_vacancy(data) is False
    assert db.get_unnotified().__len__() == 1


def test_status_transitions(db):
    db.set_status("hh_123", "sent")
    assert db.get_unnotified().__len__() == 0
    assert "sent" in VALID_STATUSES
    db.set_status("hh_123", "approved")
    db.set_status("hh_123", "skipped")
    # approved is no longer pending
    assert db.get_pending().__len__() == 0


def test_invalid_status_rejected(db):
    with pytest.raises(ValueError):
        db.set_status("hh_123", "bogus")


def test_rejected_reasons(db):
    """Rejected vacancies store reason field."""
    v = {
        "id": "test_1",
        "source": "hh",
        "title": "Test",
        "employer": "ACME",
        "url": "https://hh.ru/vacancy/1",
        "description": "desc",
        "score": 3,
        "verdict": "low",
        "cover_letter": "letter",
    }
    assert db.add_rejected(v, reason="stage1") is True
    # duplicate rejected not re-added
    assert db.add_rejected(v, reason="stage2_score") is False
    rejected = db.get_rejected(limit=10)
    assert len(rejected) == 1
    assert rejected[0]["reason"] == "stage1"
    assert rejected[0]["id"] == "test_1"


def test_stats(db):
    db.add_vacancy({"id": "a1", "title": "T", "employer": "E", "url": "u"}, status="new")
    db.add_vacancy({"id": "a2", "title": "T", "employer": "E", "url": "u"}, status="new")
    db.set_status("a1", "approved")
    stats = db.stats()
    assert stats.get("new") == 1
    assert stats.get("approved") == 1



def test_rejected_vacancy_cannot_be_reinserted_as_active(db):
    vacancy = {
        "id": "rejected-unique",
        "source": "hh",
        "title": "DevOps",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/1",
    }

    assert db.add_rejected(vacancy, reason="stage1") is True
    assert db.is_seen("rejected-unique") is True
    assert db.add_vacancy(vacancy) is False
    assert db.get_unnotified() == []


def test_active_vacancy_cannot_be_added_to_rejected_table(db):
    vacancy = {
        "id": "active-unique",
        "source": "hh",
        "title": "SRE",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/2",
    }

    assert db.add_vacancy(vacancy) is True
    assert db.add_rejected(vacancy, reason="stage1") is False
    assert db.get_rejected() == []


def test_concurrent_duplicate_inserts_are_atomic(db):
    from concurrent.futures import ThreadPoolExecutor

    vacancy = {
        "id": "concurrent-duplicate",
        "source": "hh",
        "title": "Platform Engineer",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/3",
    }

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: db.add_vacancy(vacancy), range(16)))

    assert results.count(True) == 1
    assert results.count(False) == 15
    assert len(db.get_unnotified()) == 1



def test_database_expands_home_path_and_creates_private_file(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    monkeypatch.setenv("HOME", str(tmp_path))
    db = Database("~/private/job_hunter.sqlite")
    db.init()

    database_path = Path(db.path)
    assert database_path == tmp_path / "private" / "job_hunter.sqlite"
    assert database_path.exists()
    if os.name == "posix":
        assert database_path.stat().st_mode & 0o077 == 0


def test_database_rejects_empty_or_control_character_ids(db):
    import pytest

    with pytest.raises(ValueError):
        db.add_vacancy({"id": ""})
    with pytest.raises(ValueError):
        db.add_rejected({"id": "bad\nid"}, reason="stage1")


def test_set_status_reports_missing_vacancies(db):
    vacancy = {
        "id": "status-check",
        "source": "hh",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/status",
    }

    assert db.set_status("missing-id", "sent") is False
    assert db.add_vacancy(vacancy) is True
    assert db.set_status("status-check", "sent") is True


def test_feedback_is_redacted_before_persistence(db):
    db.add_feedback(
        "feedback-redaction",
        "Contact: person@example.test; phone +1 (202) 555-0142",
    )

    feedback = db.get_recent_feedback()

    assert len(feedback) == 1
    assert "person@example.test" not in feedback[0]
    assert "+1 (202) 555-0142" not in feedback[0]


def test_database_limits_are_validated(db):
    import pytest

    with pytest.raises(ValueError):
        db.get_rejected(limit=0)
    with pytest.raises(ValueError):
        db.get_recent_feedback(limit=-1)



def test_reject_vacancy_redacts_personal_data_from_reason(db):
    vacancy = {
        "id": "redacted-rejection-reason",
        "source": "hh",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "url": "https://hh.ru/vacancy/123",
    }
    assert db.add_vacancy(vacancy) is True

    assert db.reject_vacancy(
        vacancy["id"],
        reason="manual: contact person@example.test or +1 202 555 0142",
    ) is True

    rejected = db.get_rejected()
    assert len(rejected) == 1
    assert "person@example.test" not in rejected[0]["reason"]
    assert "+1 202 555 0142" not in rejected[0]["reason"]
    assert "[REDACTED]" in rejected[0]["reason"]



def test_add_rejected_redacts_personal_data_from_reason(db):
    vacancy = {
        "id": "redacted-rejected-reason",
        "source": "hh",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "url": "https://hh.ru/vacancy/456",
    }

    assert db.add_rejected(
        vacancy,
        reason="contact person@example.test, phone +1 202 555 0142",
    ) is True

    rejected = db.get_rejected()
    assert len(rejected) == 1
    assert "person@example.test" not in rejected[0]["reason"]
    assert "+1 202 555 0142" not in rejected[0]["reason"]



def test_in_memory_database_persists_across_connections():
    db = Database(":memory:")
    try:
        db.init()
        vacancy = {
            "id": "memory-vacancy",
            "source": "hh",
            "title": "Synthetic role",
            "employer": "Synthetic Corp",
            "url": "https://example.test/jobs/memory",
        }
        assert db.add_vacancy(vacancy) is True
        assert db.is_seen("memory-vacancy") is True
        assert len(db.get_unnotified()) == 1
    finally:
        db.close()



def test_rejection_reasons_are_redacted_before_persistence(db):
    rejected = {
        "id": "reason-redaction",
        "source": "hh",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/reason",
    }

    assert db.add_rejected(rejected, "Contact: person@example.test") is True
    assert "person@example.test" not in db.get_rejected()[0]["reason"]


def test_active_rejection_reason_is_redacted(db):
    vacancy = {
        "id": "active-reason-redaction",
        "source": "hh",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/active-reason",
    }
    assert db.add_vacancy(vacancy) is True

    assert db.reject_vacancy("active-reason-redaction", "phone +1 (202) 555-0142") is True
    assert "+1 (202) 555-0142" not in db.get_rejected()[0]["reason"]


def test_pending_queries_are_bounded(db):
    for index in range(3):
        assert db.add_vacancy({
            "id": f"bounded-{index}",
            "source": "hh",
            "title": "Synthetic role",
            "employer": "Synthetic Corp",
            "url": f"https://example.test/jobs/{index}",
        }) is True

    assert len(db.get_unnotified(limit=2)) == 2
    assert len(db.get_pending(limit=1)) == 1


def test_shared_in_memory_database_persists_between_connections():
    db = Database(":memory:")
    db.init()
    vacancy = {
        "id": "memory-shared",
        "source": "hh",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/memory",
    }

    assert db.add_vacancy(vacancy) is True
    assert db.is_seen("memory-shared") is True
    db.close()


def test_schema_migrations_preserve_existing_vacancies(db):
    import sqlite3

    vacancy = {
        "id": "migration-preserved",
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/migration",
    }
    assert db.add_vacancy(vacancy) is True

    db.init()
    assert db.is_seen("migration-preserved") is True
    with sqlite3.connect(db.path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(vacancies)").fetchall()
        }
    assert {"delivery_claimed_at", "delivery_claim_token"} <= columns


def test_sqlite_backup_is_consistent_and_restorable(db, tmp_path):
    vacancy = {
        "id": "backup-integrity",
        "source": "hh",
        "title": "Synthetic Platform Engineer",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/backup",
    }
    assert db.add_vacancy(vacancy) is True

    backup_path = db.backup_to(tmp_path / "backups" / "job-hunter.sqlite")
    restored = Database(backup_path)
    try:
        restored.init()
        assert restored.is_seen("backup-integrity") is True
        assert restored.get_vacancy_by_id("backup-integrity")["title"] == "Synthetic Platform Engineer"
    finally:
        restored.close()


def test_sqlite_backup_refuses_to_overwrite_existing_file(db, tmp_path):
    backup_path = tmp_path / "existing.sqlite"
    backup_path.write_text("keep-existing-content", encoding="utf-8")

    with pytest.raises(FileExistsError):
        db.backup_to(backup_path)

    assert backup_path.read_text(encoding="utf-8") == "keep-existing-content"


def test_notification_claim_prevents_duplicate_claims(db):
    vacancy = {
        "id": "notification-claim",
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/notification",
    }
    assert db.add_vacancy(vacancy) is True

    first_claim = db.claim_unnotified()
    second_claim = db.claim_unnotified()

    assert [row["id"] for row in first_claim] == ["notification-claim"]
    assert second_claim == []
    assert db.release_delivery_claim("notification-claim", first_claim[0]["delivery_claim_token"]) is True
    assert [row["id"] for row in db.claim_unnotified()] == ["notification-claim"]


def test_notification_claim_can_be_recovered_after_lease_expiry(db):
    from datetime import datetime, timedelta, timezone

    vacancy = {
        "id": "expired-notification-claim",
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/expired-claim",
    }
    assert db.add_vacancy(vacancy) is True
    assert db.claim_unnotified(lease_seconds=300)

    expired = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    with db._connect() as connection:
        connection.execute(
            "UPDATE vacancies SET delivery_claimed_at = ? WHERE id = ?",
            (expired, "expired-notification-claim"),
        )

    assert [row["id"] for row in db.claim_unnotified()] == ["expired-notification-claim"]


def test_notification_claims_are_atomic_across_database_instances(db, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    second_db = Database(db.path)
    vacancy = {
        "id": "cross-process-notification-claim",
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Synthetic Corp",
        "url": "https://example.test/jobs/cross-process-claim",
    }
    assert db.add_vacancy(vacancy) is True

    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(
            lambda database: database.claim_unnotified(),
            (db, second_db),
        ))

    assert sum(len(claim) for claim in claims) == 1
    second_db.close()


def test_legacy_schema_migration_keeps_existing_rows(tmp_path):
    import sqlite3

    from modules.database import SCHEMA

    database_path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            """INSERT INTO vacancies
               (id, source, title, employer, url, description, score, verdict,
                cover_letter, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "legacy-record",
                "hh",
                "Legacy SRE",
                "Synthetic Corp",
                "https://example.test/jobs/legacy",
                "",
                8,
                "legacy",
                "",
                "new",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ),
        )
        connection.execute("PRAGMA user_version = 1")

    database = Database(database_path)
    try:
        database.init()
        assert database.is_seen("legacy-record") is True
        assert database.get_vacancy_by_id("legacy-record")["title"] == "Legacy SRE"
        with sqlite3.connect(database_path) as connection:
            assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
    finally:
        database.close()
