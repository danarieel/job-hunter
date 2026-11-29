"""Tests for the SQLite storage layer."""
import tempfile
import os
import pytest

from modules.database import Database, VALID_STATUSES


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
