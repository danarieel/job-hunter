"""Tests for the pluggable vacancy sources framework."""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
for import_path in (SRC, ROOT):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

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
async def test_rate_limiter_serializes_concurrent_acquisitions():
    rl = RateLimiter(rate=30.0, burst=1)
    start = asyncio.get_running_loop().time()
    await asyncio.gather(*(rl.acquire() for _ in range(4)))
    elapsed = asyncio.get_running_loop().time() - start
    assert elapsed >= 0.08


def test_rate_limiter_rejects_invalid_configuration():
    with pytest.raises(ValueError):
        RateLimiter(rate=0)
    with pytest.raises(ValueError):
        RateLimiter(rate=1, burst=0)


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
async def test_circuit_breaker_limits_half_open_probes():
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01, half_open_max_calls=1)
    await cb.record_failure()
    assert await cb.can_execute() is False

    await asyncio.sleep(0.02)
    assert await cb.can_execute() is True
    assert await cb.can_execute() is False

    await cb.record_success()
    assert cb.state == "closed"
    assert await cb.can_execute() is True


@pytest.mark.asyncio
async def test_circuit_breaker_reopens_after_failed_probe():
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01, half_open_max_calls=1)
    await cb.record_failure()
    await asyncio.sleep(0.02)

    assert await cb.can_execute() is True
    await cb.record_failure()
    assert cb.state == "open"
    assert await cb.can_execute() is False


def test_source_rejects_zero_timeout_and_retry_count():
    with pytest.raises(ValueError):
        _MockSource(timeout=0)
    with pytest.raises(ValueError):
        _MockSource(max_retries=0)
    with pytest.raises(ValueError):
        _MockSource(rate_limit=0)



def test_hh_parser_tolerates_malformed_optional_fields() -> None:
    source = get_source("hh")
    vacancy = source._parse_item({
        "id": 123,
        "name": "SRE",
        "employer": "unexpected-string",
        "salary": "unexpected-string",
        "snippet": None,
        "area": [],
        "experience": "unexpected-string",
        "work_format": ["REMOTE"],
        "created_at": "not-a-date",
    })

    assert vacancy is not None
    assert vacancy.id == "hh:123"
    assert vacancy.title == "SRE"
    assert vacancy.employer == ""
    assert vacancy.salary_min is None
    assert vacancy.remote is True
    assert vacancy.posted_at is None
    assert source._parse_item({"name": "missing id"}) is None


@pytest.mark.asyncio
async def test_hh_source_uses_configured_static_token(monkeypatch) -> None:
    from configs import config
    from modules.sources import get_source

    monkeypatch.setattr(config, "HH_ACCESS_TOKEN", "synthetic-token")
    monkeypatch.setattr(config, "HH_TOKEN_EXPIRES_AT", 0)
    monkeypatch.setattr(config, "HH_CLIENT_ID", "")
    monkeypatch.setattr(config, "HH_CLIENT_SECRET", "")
    source = get_source("hh")

    assert await source.auth_headers() == {"Authorization": "Bearer synthetic-token"}



@pytest.mark.asyncio
async def test_telegram_source_never_starts_interactive_login(monkeypatch, tmp_path) -> None:
    import os

    import modules.sources.telegram as telegram_module

    class FakeTelegramClient:
        def __init__(self, session, api_id, api_hash):
            self.session = session
            self.connected = False
            self.disconnected = False

        async def connect(self):
            self.connected = True

        async def is_user_authorized(self):
            return False

        async def disconnect(self):
            self.disconnected = True

        async def start(self, **kwargs):
            raise AssertionError("Interactive login must not be started")

    monkeypatch.setattr(telegram_module, "TELETHON_AVAILABLE", True)
    monkeypatch.setattr(telegram_module, "TelegramClient", FakeTelegramClient)
    source = telegram_module.TelegramSource(
        channels=["synthetic_channel"],
        api_id=123,
        api_hash="synthetic-hash",
        session=str(tmp_path / "session"),
    )

    vacancies = await source.fetch_vacancies("synthetic_channel")

    assert vacancies == []
    session_file = tmp_path / "session.session"
    assert session_file.exists()
    if os.name == "posix":
        assert session_file.stat().st_mode & 0o077 == 0



@pytest.mark.asyncio
async def test_cancelled_half_open_source_request_releases_probe_slot() -> None:
    class BlockingSource(BaseSource):
        SOURCE_KEY = "blocking"

        async def fetch_vacancies(self, query, page=0, per_page=50, **extra_params):
            await asyncio.Event().wait()
            return []

    source = BlockingSource(rate_limit=100)
    source.circuit.failure_threshold = 1
    source.circuit.recovery_timeout = 0.01
    await source.circuit.record_failure()
    await asyncio.sleep(0.02)

    async with source:
        task = asyncio.create_task(source.search("synthetic"))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert await source.circuit.can_execute() is True
    assert await source.circuit.can_execute() is False



@pytest.mark.asyncio
async def test_late_failure_extends_open_circuit_recovery_window() -> None:
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.05)
    await cb.record_failure()
    await asyncio.sleep(0.03)
    await cb.record_failure()

    assert cb.state == "open"
    assert await cb.can_execute() is False
    await asyncio.sleep(0.06)
    assert await cb.can_execute() is True



@pytest.mark.asyncio
async def test_hh_source_refreshes_oauth_token_after_401(monkeypatch) -> None:
    from unittest.mock import AsyncMock

    from modules.sources.hh import HHSource

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError("HTTP error")

        def json(self):
            return self.payload

    class FakeHTTPClient:
        def __init__(self):
            self.responses = [
                FakeResponse(401, {}),
                FakeResponse(200, {"items": []}),
            ]
            self.headers = []

        async def get(self, url, params, headers):
            self.headers.append(headers)
            return self.responses.pop(0)

    source = HHSource()
    fake_client = FakeHTTPClient()
    source._client = fake_client
    monkeypatch.setattr("configs.config.HH_CLIENT_ID", "synthetic-client")
    monkeypatch.setattr("configs.config.HH_CLIENT_SECRET", "synthetic-secret")
    monkeypatch.setattr(
        source,
        "auth_headers",
        AsyncMock(side_effect=[
            {"Authorization": "Bearer stale-token"},
            {"Authorization": "Bearer fresh-token"},
        ]),
    )

    vacancies = await source.fetch_vacancies("DevOps")

    assert vacancies == []
    assert fake_client.headers == [
        {"Authorization": "Bearer stale-token"},
        {"Authorization": "Bearer fresh-token"},
    ]
    assert source.auth_headers.await_count == 2



def test_source_components_reject_non_finite_limits() -> None:
    with pytest.raises(ValueError):
        RateLimiter(rate=float("nan"))
    with pytest.raises(ValueError):
        RateLimiter(rate=1, burst=float("inf"))
    with pytest.raises(ValueError):
        CircuitBreaker(recovery_timeout=float("inf"))
    with pytest.raises(ValueError):
        _MockSource(timeout=float("nan"))


@pytest.mark.asyncio
async def test_source_search_rejects_invalid_pagination_and_adapter_result() -> None:
    class InvalidResultSource(BaseSource):
        SOURCE_KEY = "invalid-result"

        async def fetch_vacancies(self, query, page=0, per_page=50, **extra_params):
            return None

    source = InvalidResultSource(rate_limit=100)
    with pytest.raises(ValueError):
        await source.search("synthetic", page=-1)

    async with source:
        with pytest.raises(TypeError, match="non-list result"):
            await source.search("synthetic")


@pytest.mark.asyncio
async def test_hh_api_pagination_is_bounded_and_missing_fields_are_tolerated(monkeypatch):
    import httpx

    from modules.sources.hh import HHSource

    requested = []

    def handler(request):
        requested.append(request)
        return httpx.Response(
            200,
            json={
                "items": [
                    {"id": "missing-fields-1", "name": "Synthetic SRE"},
                    {"id": "missing-fields-2"},
                ]
            },
        )

    monkeypatch.setattr("configs.config.HH_ACCESS_TOKEN", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_ID", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        vacancies = await source.fetch_vacancies("DevOps", page=2, per_page=500)
    finally:
        await source._client.aclose()

    assert requested[0].url.params["page"] == "2"
    assert requested[0].url.params["per_page"] == "100"
    assert [vacancy.id for vacancy in vacancies] == [
        "hh:missing-fields-1",
        "hh:missing-fields-2",
    ]
    assert vacancies[0].employer == ""
    assert vacancies[1].title == ""


@pytest.mark.asyncio
async def test_hh_api_503_is_propagated_as_http_status_error(monkeypatch):
    import httpx

    from modules.sources.hh import HHSource

    monkeypatch.setattr("configs.config.HH_ACCESS_TOKEN", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_ID", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(503, json={"description": "synthetic outage"})
        )
    )
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await source.fetch_vacancies("DevOps")
    finally:
        await source._client.aclose()


@pytest.mark.asyncio
async def test_hh_api_rate_limit_is_classified_for_retry(monkeypatch):
    import httpx

    from modules.sources import RateLimitError
    from modules.sources.hh import HHSource

    monkeypatch.setattr("configs.config.HH_ACCESS_TOKEN", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_ID", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(429))
    )
    try:
        with pytest.raises(RateLimitError):
            await source.fetch_vacancies("DevOps")
    finally:
        await source._client.aclose()


@pytest.mark.asyncio
async def test_hh_api_malformed_json_does_not_return_partial_vacancies(monkeypatch):
    import httpx

    from modules.sources.hh import HHSource

    monkeypatch.setattr("configs.config.HH_ACCESS_TOKEN", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_ID", "")
    monkeypatch.setattr("configs.config.HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"{not-json")
        )
    )
    try:
        with pytest.raises(ValueError):
            await source.fetch_vacancies("DevOps")
    finally:
        await source._client.aclose()
