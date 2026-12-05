"""Regression tests for bounded LLM context and provider failures."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from modules import hunter
from modules.sources import BaseSource, Vacancy, register_source


class _Response:
    def __init__(self, payload: object) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> object:
        return self.payload


@pytest.mark.asyncio
async def test_openrouter_retries_invalid_structured_output(monkeypatch) -> None:
    fake_client = AsyncMock()
    fake_client.post.side_effect = [
        _Response({"choices": [{"message": {"content": "not-json"}}]}),
        _Response({"choices": [{"message": {"content": "still-not-json"}}]}),
    ]
    monkeypatch.setattr(hunter.asyncio, "sleep", AsyncMock())

    with pytest.raises(hunter.LLMResponseError):
        await hunter._openrouter(fake_client, "synthetic prompt", stage=1)

    assert fake_client.post.await_count == 2


@pytest.mark.asyncio
async def test_openrouter_timeout_is_classified_as_provider_unavailable(monkeypatch) -> None:
    fake_client = AsyncMock()
    fake_client.post.side_effect = httpx.TimeoutException("synthetic timeout")
    monkeypatch.setattr(hunter.asyncio, "sleep", AsyncMock())

    with patch("modules.hunter.config.OPENROUTER_API_KEY", "synthetic-key"):
        with pytest.raises(hunter.LLMProviderError):
            await hunter._openrouter(fake_client, "synthetic prompt", stage=1)

    assert fake_client.post.await_count == 2


@pytest.mark.asyncio
async def test_ollama_unavailable_is_reported_without_provider_fallback(monkeypatch) -> None:
    fake_client = AsyncMock()
    fake_client.post.side_effect = httpx.ConnectError("synthetic connection failure")
    monkeypatch.setattr(hunter.asyncio, "sleep", AsyncMock())

    with pytest.raises(hunter.LLMProviderError):
        await hunter._ollama(fake_client, "synthetic prompt", stage=1)

    assert fake_client.post.await_count == 2


@pytest.mark.asyncio
async def test_screening_stage2_bounds_context_and_skips_cover_letter(monkeypatch) -> None:
    fake_llm = AsyncMock(
        return_value={"score": 8, "verdict": "Synthetic fit", "cover_letter": ""}
    )
    monkeypatch.setattr(hunter, "_llm", fake_llm)
    vacancy = {
        "title": "Synthetic SRE",
        "employer": "Example Systems",
        "description": "D" * 50_000,
        "url": "https://example.test/" + "u" * 2_000,
        "location": "L" * 5_000,
        "skills": ["K" * 500 for _ in range(500)],
    }

    result = await hunter._stage2(
        AsyncMock(),
        vacancy,
        resume="R" * 50_000,
        feedback=["F" * 2_000],
        generate_cover_letter=False,
    )
    prompt = fake_llm.await_args.args[1]

    assert result["score"] == 8
    assert result["cover_letter"] == ""
    assert len(prompt) < 36_000
    assert "SCREENING MODE" in prompt
    assert len("R" * 50_000) > len(prompt)



class _ProviderFailureSource(BaseSource):
    SOURCE_KEY = "provider_failure_test"

    async def fetch_vacancies(self, query, page, per_page, **extra_params):
        return [
            Vacancy(
                id=f"synthetic:provider-{index}",
                source=self.SOURCE_KEY,
                title="Synthetic Platform Engineer",
                employer="Example Systems",
                url="https://example.test/jobs/provider",
                description="Synthetic Linux infrastructure role",
            )
            for index in range(2)
        ]


register_source(_ProviderFailureSource)


@pytest.mark.asyncio
async def test_harvest_stops_llm_work_after_provider_becomes_unavailable(
    tmp_path,
    monkeypatch,
) -> None:
    from modules.database import Database

    database = Database(tmp_path / "provider-failure.sqlite")
    database.init()
    monkeypatch.setattr(hunter.config, "HH_QUERIES", ["Synthetic"])
    monkeypatch.setattr(hunter.config, "MAX_VACANCIES_PER_CYCLE", 10)
    stage1 = AsyncMock(side_effect=hunter.LLMProviderError("synthetic outage"))
    monkeypatch.setattr(hunter, "_stage1", stage1)

    added = await hunter.harvest_all_sources(
        database,
        sources=["provider_failure_test"],
    )

    assert added == 0
    assert stage1.await_count == 1
    assert database.get_unnotified() == []



@pytest.mark.asyncio
async def test_stage2_rejects_fractional_scores(monkeypatch) -> None:
    monkeypatch.setattr(
        hunter,
        "_llm",
        AsyncMock(
            return_value={
                "score": 8.5,
                "verdict": "Synthetic match",
                "cover_letter": "",
            }
        ),
    )

    with pytest.raises(hunter.LLMResponseError, match="invalid score"):
        await hunter._stage2(AsyncMock(), {"title": "Synthetic SRE"})
