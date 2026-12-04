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

def test_deduplication_is_global_across_active_and_rejected(db):
    """A vacancy ID must never exist in both tables."""
    rejected = {
        "id": "shared-rejected",
        "source": "hh",
        "title": "Rejected role",
        "employer": "Acme",
        "url": "https://hh.ru/vacancy/1",
    }
    assert db.add_rejected(rejected, reason="stage1") is True
    assert db.add_vacancy(rejected) is False

    active = {
        "id": "shared-active",
        "source": "hh",
        "title": "Active role",
        "employer": "Acme",
        "url": "https://hh.ru/vacancy/2",
    }
    assert db.add_vacancy(active) is True
    assert db.add_rejected(active, reason="stage1") is False

def test_is_seen_includes_rejected_vacancies(db):
    vacancy = {
        "id": "rejected-is-seen",
        "source": "hh",
        "title": "Rejected role",
        "employer": "Acme",
        "url": "https://hh.ru/vacancy/3",
    }
    assert db.add_rejected(vacancy, reason="stage1") is True
    assert db.is_seen("rejected-is-seen") is True

def test_concurrent_duplicate_inserts_are_safe(db):
    from concurrent.futures import ThreadPoolExecutor

    vacancy = {
        "id": "concurrent-duplicate",
        "source": "hh",
        "title": "DevOps Engineer",
        "employer": "Acme",
        "url": "https://hh.ru/vacancy/4",
    }
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: db.add_vacancy(vacancy), range(16)))
    assert results.count(True) == 1
    assert results.count(False) == 15
    assert len(db.get_unnotified()) == 1


def test_database_creates_missing_parent_directory(tmp_path):
    path = tmp_path / "nested" / "data" / "jobs.sqlite"
    database = Database(str(path))
    database.init()
    assert path.exists()
