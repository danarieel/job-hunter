"""Tests for the hunter module (synthetic generation + mocked LLM stages)."""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from modules import hunter
from modules.database import Database


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "test_job_hunter.sqlite"))
    d.init()
    return d


def test_generate_synthetic_vacancies():
    """Synthetic generator produces stable IDs and correct fields."""
    vacs = hunter.generate_synthetic_vacancies(per_query=1, seed=42)
    assert len(vacs) == 6  # HH_QUERIES has 6 entries by default
    for v in vacs:
        assert v["source"] == "synthetic"
        assert "synth_" in v["id"]
        assert v["title"]
        assert v["employer"]
        assert v["url"] == ""
        assert v["description"]

    # Same seed -> same IDs
    vacs2 = hunter.generate_synthetic_vacancies(per_query=1, seed=42)
    assert [v["id"] for v in vacs] == [v["id"] for v in vacs2]

    # Different seed -> different IDs
    vacs3 = hunter.generate_synthetic_vacancies(per_query=1, seed=99)
    assert [v["id"] for v in vacs] != [v["id"] for v in vacs3]

    # Empty queries falls back to defaults
    vacs_empty = hunter.generate_synthetic_vacancies(queries=[], per_query=1, seed=1)
    assert len(vacs_empty) == 3  # default fallback list has 3 items


@pytest.mark.asyncio
async def test_stage1_returns_bool():
    """Stage1 returns bool relevance from mocked LLM."""
    client = AsyncMock()
    v = {"title": "DevOps", "description": "Linux Docker", "employer": "Test"}
    with patch("modules.hunter._llm", new=AsyncMock(return_value={"relevant": True})):
        assert await hunter._stage1(client, v) is True
    with patch("modules.hunter._llm", new=AsyncMock(return_value={"relevant": False})):
        assert await hunter._stage1(client, v) is False


@pytest.mark.asyncio
async def test_stage2_returns_parsed():
    """Stage2 returns score/verdict/cover_letter from mocked LLM."""
    client = AsyncMock()
    mock_llm = AsyncMock(return_value={
        "score": 7,
        "verdict": "Плюсы: ... Минусы: ...",
        "cover_letter": "Здравствуйте! ..."
    })
    with patch("modules.hunter._llm", new=mock_llm):
        v = {"title": "DevOps", "description": "Linux", "employer": "Test"}
        result = await hunter._stage2(client, v, "resume text")
        assert result["score"] == 7
        assert "Плюсы" in result["verdict"]
        assert "Здравствуйте" in result["cover_letter"]


@pytest.mark.asyncio
async def test_harvest_uses_registered_source_pipeline(db):
    """The compatibility entry point must not bypass authenticated source adapters."""
    with patch(
        "modules.hunter.harvest_all_sources",
        new=AsyncMock(return_value=0),
    ) as harvest_sources:
        added = await hunter.harvest(db)
    assert added == 0
    harvest_sources.assert_awaited_once_with(db, ["all"])


def test_detect_vacancy_language_cyrillic() -> None:
    """Cyrillic vacancy text -> 'ru' (cover letter must be written in Russian)."""
    assert hunter._detect_vacancy_language({"title": "DevOps", "description": "Linux, Docker"}) == "en"
    assert hunter._detect_vacancy_language({
        "title": "Инженер DevOps",
        "description": "Ищем Linux, Docker, PostgreSQL специалиста",
    }) == "ru"


@pytest.mark.asyncio
async def test_stage2_prompt_mentions_language_and_traps() -> None:
    """Stage2 prompt must instruct letter language (vacancy language) and trap handling."""
    client = AsyncMock()
    mock_llm = AsyncMock(return_value={"score": 7, "verdict": "ok", "cover_letter": "letter"})
    with patch("modules.hunter._llm", new=mock_llm):
        await hunter._stage2(client, {
            "title": "DevOps",
            "description": "Linux",
            "employer": "Test",
        }, "resume text")
        prompt = mock_llm.call_args[0][1]
        assert "ЯЗЫК" in prompt
        assert "ЛОВУШКИ" in prompt

    mock_llm_en = AsyncMock(return_value={"score": 7, "verdict": "ok", "cover_letter": "letter"})
    with patch("modules.hunter._llm", new=mock_llm_en):
        await hunter._stage2(client, {
            "title": "SRE",
            "description": "Kubernetes",
            "employer": "Test",
        }, "resume text")
        prompt_en = mock_llm_en.call_args[0][1]
        assert "английском" in prompt_en

@pytest.mark.asyncio
async def test_stage1_invalid_llm_response_is_not_treated_as_irrelevant():
    """Provider failures must not permanently reject vacancies."""
    client = AsyncMock()
    with patch("modules.hunter._llm", new=AsyncMock(return_value={})):
        with pytest.raises(hunter.LLMResponseError):
            await hunter._stage1(client, {
                "title": "DevOps Engineer",
                "description": "Linux and Docker",
                "employer": "Test",
            })


@pytest.mark.asyncio
async def test_stage2_invalid_score_is_not_treated_as_low_score():
    """Malformed model output must defer processing instead of rejecting a job."""
    client = AsyncMock()
    with patch("modules.hunter._llm", new=AsyncMock(return_value={"verdict": "ok"})):
        with pytest.raises(hunter.LLMResponseError):
            await hunter._stage2(client, {
                "title": "DevOps Engineer",
                "description": "Linux and Docker",
                "employer": "Test",
            }, "resume")

@pytest.mark.asyncio
async def test_ollama_uses_stage_specific_model(monkeypatch):
    from unittest.mock import MagicMock

    client = AsyncMock()
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"response": '{"ok": true}'}
    client.post = AsyncMock(return_value=response)
    monkeypatch.setattr(hunter.config, "MODEL_STAGE1", "model-stage-one")
    monkeypatch.setattr(hunter.config, "MODEL_STAGE2", "model-stage-two")

    result = await hunter._ollama(client, "prompt", stage=2)

    assert result == {"ok": True}
    assert client.post.call_args.kwargs["json"]["model"] == "model-stage-two"

@pytest.mark.asyncio
async def test_hh_authentication_refreshes_after_unauthorized_response(monkeypatch):
    from unittest.mock import MagicMock
    from modules.sources import hh as hh_module

    monkeypatch.setattr(hh_module.config, "HH_ACCESS_TOKEN", "expired-token")
    monkeypatch.setattr(hh_module.config, "HH_TOKEN_EXPIRES_AT", 0)
    monkeypatch.setattr(hh_module.config, "HH_CLIENT_ID", "client-id")
    monkeypatch.setattr(hh_module.config, "HH_CLIENT_SECRET", "client-secret")

    unauthorized = MagicMock()
    unauthorized.status_code = 401
    success = MagicMock()
    success.status_code = 200
    success.json.return_value = {"items": []}
    token_response = MagicMock()
    token_response.json.return_value = {
        "access_token": "refreshed-token",
        "expires_in": 3600,
    }

    source = hh_module.HHSource()
    source._client = AsyncMock()
    source._client.get = AsyncMock(side_effect=[unauthorized, success])
    source._client.post = AsyncMock(return_value=token_response)

    assert await source.fetch_vacancies("DevOps") == []
    assert source._client.get.await_count == 2
    assert source._client.get.await_args_list[0].kwargs["headers"] == {
        "Authorization": "Bearer expired-token"
    }
    assert source._client.get.await_args_list[1].kwargs["headers"] == {
        "Authorization": "Bearer refreshed-token"
    }


@pytest.mark.asyncio
async def test_harvest_compatibility_entry_uses_registered_pipeline(monkeypatch, db):
    import main as app_main

    monkeypatch.setattr(
        app_main.hunter,
        "harvest_all_sources",
        AsyncMock(return_value=2),
    )
    monkeypatch.setattr(
        app_main.tg_bot,
        "send_pending_cards",
        AsyncMock(return_value=2),
    )

    assert await app_main._one_harvest(db) == 2
    app_main.hunter.harvest_all_sources.assert_awaited_once_with(db, ["all"])

@pytest.mark.asyncio
async def test_harvest_interval_is_validated(monkeypatch):
    import main as app_main

    monkeypatch.setattr(app_main.config, "HARVEST_INTERVAL", "not-a-number")
    assert app_main._parse_interval() == 900
    monkeypatch.setattr(app_main.config, "HARVEST_INTERVAL", "0")
    assert app_main._parse_interval() == 900
    monkeypatch.setattr(app_main.config, "HARVEST_INTERVAL", "30")
    assert app_main._parse_interval() == 30

@pytest.mark.asyncio
async def test_llm_does_not_fall_back_to_ollama_when_openrouter_key_missing(monkeypatch):
    monkeypatch.setattr(hunter.config, "USE_OPENROUTER", True)
    monkeypatch.setattr(hunter.config, "OPENROUTER_API_KEY", "")
    with pytest.raises(hunter.LLMResponseError, match="OPENROUTER_API_KEY"):
        await hunter._llm(AsyncMock(), "prompt")
