"""Tests for the pluggable vacancy sources framework."""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from modules.sources import (
    BaseSource,
    CircuitBreaker,
    RateLimiter,
    Vacancy,
    get_source,
    list_sources,
    register_source,
)


@pytest.fixture
def db(tmp_path):
    from modules.database import Database
    d = Database(str(tmp_path / "test_job_hunter.sqlite"))
    d.init()
    return d


class _MockSource(BaseSource):
    SOURCE_KEY = "mock"

    async def fetch_vacancies(self, query, page=0, per_page=50, **extra_params):
        return [
            Vacancy(
                id=f"mock:{i}",
                source="mock",
                title=f"{query} role {i}",
                employer="Mock Corp",
                url=f"https://mock.example/{i}",
                description="mock description",
                salary_min=100_000,
                salary_max=200_000,
                currency="RUB",
                location="Remote",
                remote=True,
            )
            for i in range(min(per_page, 3))
        ]


register_source(_MockSource)


def test_register_and_list_sources():
    assert "mock" in list_sources()


def test_get_source_instantiates():
    src = get_source("mock")
    assert src.SOURCE_KEY == "mock"
    assert isinstance(src, BaseSource)


def test_unknown_source_raises():
    with pytest.raises(ValueError):
        get_source("nonexistent")


def test_vacancy_dataclass():
    v = Vacancy(
        id="mock:1",
        source="mock",
        title="DevOps Engineer",
        employer="ACME",
        url="https://example.com/1",
        description="linux docker",
    )
    d = v.to_db_dict()
    assert d["id"] == "mock:1"
    assert d["source"] == "mock"
    assert d["title"] == "DevOps Engineer"
    assert d["score"] is None


@pytest.mark.asyncio
async def test_rate_limiter_serializes_concurrent_callers():
    rl = RateLimiter(rate=10.0, burst=1)
    start = asyncio.get_running_loop().time()
    await asyncio.gather(rl.acquire(), rl.acquire(), rl.acquire())
    elapsed = asyncio.get_running_loop().time() - start
    assert elapsed >= 0.15


def test_rate_limiter_rejects_invalid_rate():
    with pytest.raises(ValueError):
        RateLimiter(rate=0)


@pytest.mark.asyncio
async def test_circuit_breaker_transitions():
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.5, half_open_max_calls=1)
    assert await cb.can_execute() is True

    await cb.record_failure()
    assert cb.state == "closed"
    await cb.record_failure()
    assert cb.state == "open"
    assert await cb.can_execute() is False

    await asyncio.sleep(0.6)
    assert cb.state == "half-open"
    assert await cb.can_execute() is True
    assert await cb.can_execute() is False
    await cb.record_success()
    await asyncio.sleep(0.01)
    assert cb.state == "closed"


@pytest.mark.asyncio
async def test_harvest_all_sources_mock(db):
    from modules import hunter
    with patch("modules.hunter._stage1", new=AsyncMock(return_value=True)), \
         patch("modules.hunter._stage2", new=AsyncMock(return_value={
             "score": 8,
             "verdict": "ok",
             "cover_letter": "letter",
         })), \
         patch("modules.hunter._fetch_resume_text", new=AsyncMock(return_value="resume")):
        added = await hunter.harvest_all_sources(db, sources=["mock"])
        assert added == 3
        # Idempotent: dedup prevents re-adding
        added_again = await hunter.harvest_all_sources(db, sources=["mock"])
        assert added_again == 0


def test_telegram_source_registered() -> None:
    """Telegram source must be part of the pluggable source registry."""
    from modules.sources import get_source
    assert "telegram" in list_sources()
    src = get_source("telegram")
    assert src.SOURCE_KEY == "telegram"
    assert isinstance(src, BaseSource)


@pytest.mark.asyncio
async def test_telegram_source_without_credentials_returns_empty() -> None:
    """Telegram source must fail gracefully (no creds) and return no vacancies."""
    from modules.sources import get_source
    src = get_source("telegram")
    vacancies = await src.fetch_vacancies(query="some_channel", page=0, per_page=10)
    assert vacancies == []

@pytest.mark.asyncio
async def test_telegram_source_respects_disabled_flag(monkeypatch) -> None:
    """Credentials must not silently override the explicit opt-in setting."""
    from modules.sources import get_source
    from modules.sources import telegram as telegram_module

    monkeypatch.setattr(telegram_module.config, "USE_TELEGRAM_CHANNELS", False)
    monkeypatch.setattr(telegram_module.config, "TELEGRAM_API_ID", 12345)
    monkeypatch.setattr(telegram_module.config, "TELEGRAM_API_HASH", "configured")
    source = get_source("telegram")
    vacancies = await source.fetch_vacancies(query="some_channel", page=0, per_page=10)
    assert vacancies == []

@pytest.mark.asyncio
async def test_hh_source_skips_when_oauth_is_not_configured(monkeypatch) -> None:
    from modules.sources import hh as hh_module

    monkeypatch.setattr(hh_module.config, "HH_ACCESS_TOKEN", "")
    monkeypatch.setattr(hh_module.config, "HH_TOKEN_EXPIRES_AT", 0)
    monkeypatch.setattr(hh_module.config, "HH_CLIENT_ID", "")
    monkeypatch.setattr(hh_module.config, "HH_CLIENT_SECRET", "")
    source = hh_module.HHSource()
    vacancies = await source.fetch_vacancies(query="DevOps", page=0, per_page=10)
    assert vacancies == []


@pytest.mark.asyncio
async def test_hh_source_uses_configured_bearer_token(monkeypatch) -> None:
    from modules.sources import hh as hh_module

    monkeypatch.setattr(hh_module.config, "HH_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(hh_module.config, "HH_TOKEN_EXPIRES_AT", 0)
    source = hh_module.HHSource()
    assert await source._auth_headers() == {"Authorization": "Bearer test-token"}

@pytest.mark.asyncio
async def test_llm_failure_does_not_abort_remaining_vacancies(db):
    from modules import hunter

    with patch(
        "modules.hunter._stage1",
        new=AsyncMock(side_effect=[
            hunter.LLMResponseError("provider returned invalid JSON"),
            True,
            True,
        ]),
    ), patch(
        "modules.hunter._stage2",
        new=AsyncMock(return_value={
            "score": 8,
            "verdict": "ok",
            "cover_letter": "",
        }),
    ), patch(
        "modules.hunter._fetch_resume_text",
        new=AsyncMock(return_value="resume"),
    ):
        added = await hunter.harvest_all_sources(db, sources=["mock"])

    assert added == 2
    assert len(db.get_unnotified()) == 2

@pytest.mark.asyncio
async def test_circuit_breaker_stays_open_after_late_half_open_success():
    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=0.01,
        half_open_max_calls=2,
    )
    await cb.record_failure()
    await asyncio.sleep(0.02)

    assert await cb.can_execute() is True
    assert await cb.can_execute() is True
    await cb.record_failure()
    await cb.record_success()

    assert cb.state == "open"
    assert await cb.can_execute() is False
