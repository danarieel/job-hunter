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
async def test_harvest_routes_to_source_adapters(db):
    """The public harvest entry point must not bypass the adapter registry."""
    with patch(
        "modules.hunter.harvest_all_sources",
        new=AsyncMock(return_value=0),
    ) as harvest_all:
        assert await hunter.harvest(db) == 0
    harvest_all.assert_awaited_once_with(db, sources=None)


@pytest.mark.asyncio
async def test_llm_does_not_silently_switch_provider_when_key_is_missing():
    with (
        patch("modules.hunter.config.USE_OPENROUTER", True),
        patch("modules.hunter.config.OPENROUTER_API_KEY", ""),
    ):
        with pytest.raises(hunter.LLMResponseError):
            await hunter._llm(AsyncMock(), "synthetic prompt")


@pytest.mark.asyncio
async def test_stage1_rejects_non_boolean_relevance():
    client = AsyncMock()
    vacancy = {"title": "DevOps", "description": "Linux Docker", "employer": "Synthetic"}
    with patch("modules.hunter._llm", new=AsyncMock(return_value={"relevant": "false"})):
        with pytest.raises(hunter.LLMResponseError):
            await hunter._stage1(client, vacancy)


@pytest.mark.asyncio
async def test_stage2_rejects_out_of_range_score():
    client = AsyncMock()
    vacancy = {"title": "DevOps", "description": "Linux", "employer": "Synthetic"}
    with patch(
        "modules.hunter._llm",
        new=AsyncMock(return_value={"score": 99, "verdict": "bad", "cover_letter": ""}),
    ):
        with pytest.raises(hunter.LLMResponseError):
            await hunter._stage2(client, vacancy, "synthetic resume")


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
async def test_chat_answer_requires_a_string_answer():
    client = AsyncMock()
    with patch("modules.hunter._llm", new=AsyncMock(return_value={"answer": "Synthetic answer"})):
        assert await hunter.chat_answer(client, "synthetic question") == "Synthetic answer"

    with patch("modules.hunter._llm", new=AsyncMock(return_value={"answer": ["not", "text"]})):
        assert await hunter.chat_answer(client, "synthetic question") == "Не удалось подготовить ответ."


@pytest.mark.asyncio
async def test_chat_answer_handles_provider_unavailability():
    client = AsyncMock()
    with patch(
        "modules.hunter._llm",
        new=AsyncMock(side_effect=hunter.LLMResponseError("synthetic provider failure")),
    ):
        answer = await hunter.chat_answer(client, "synthetic question")

    assert "временно недоступен" in answer


@pytest.mark.asyncio
async def test_resume_fetch_rejects_non_https_and_private_hosts(monkeypatch):
    monkeypatch.setattr(hunter.config, "RESUME_TEXT", "Synthetic fallback resume")

    assert await hunter._fetch_resume_text("http://example.test/resume") == "Synthetic fallback resume"
    assert await hunter._fetch_resume_text("https://127.0.0.1/resume") == "Synthetic fallback resume"
    assert await hunter._fetch_resume_text("https://localhost/resume") == "Synthetic fallback resume"


@pytest.mark.asyncio
async def test_openrouter_timeout_is_retried_and_reported_without_leaking_details():
    import httpx

    client = AsyncMock()
    client.post.side_effect = httpx.ReadTimeout("synthetic timeout")

    with (
        patch("modules.hunter.config.OPENROUTER_MODEL_STAGE1", "synthetic-model"),
        patch("modules.hunter.config.OPENROUTER_BASE_URL", "https://provider.example.test/v1"),
        patch("modules.hunter.config.OPENROUTER_API_KEY", "synthetic-api-key"),
        patch("modules.hunter.asyncio.sleep", new=AsyncMock()),
        pytest.raises(hunter.LLMResponseError, match="OpenRouter request failed"),
    ):
        await hunter._openrouter(client, "synthetic prompt", stage=1)

    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_openrouter_rejects_malformed_structured_output():
    client = AsyncMock()
    response = type(
        "FakeResponse",
        (),
        {
            "raise_for_status": lambda self: None,
            "json": lambda self: {"choices": [{"message": {"content": "not-json"}}]},
        },
    )()
    client.post.return_value = response

    with (
        patch("modules.hunter.config.OPENROUTER_MODEL_STAGE1", "synthetic-model"),
        patch("modules.hunter.config.OPENROUTER_BASE_URL", "https://provider.example.test/v1"),
        patch("modules.hunter.config.OPENROUTER_API_KEY", "synthetic-api-key"),
        patch("modules.hunter.asyncio.sleep", new=AsyncMock()),
        pytest.raises(hunter.LLMResponseError),
    ):
        await hunter._openrouter(client, "synthetic prompt", stage=1)

    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_ollama_unavailable_is_reported_as_provider_error():
    import httpx

    client = AsyncMock()
    client.post.side_effect = httpx.ConnectError("synthetic Ollama outage")

    with (
        patch("modules.hunter.config.MODEL_STAGE1", "synthetic-local-model"),
        patch("modules.hunter.config.OLLAMA_URL", "http://ollama.example.test/api/generate"),
        patch("modules.hunter.asyncio.sleep", new=AsyncMock()),
        pytest.raises(hunter.LLMResponseError, match="Ollama request failed"),
    ):
        await hunter._ollama(client, "synthetic prompt", stage=1)

    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_ollama_rejects_invalid_json_response():
    client = AsyncMock()
    response = type(
        "FakeResponse",
        (),
        {
            "raise_for_status": lambda self: None,
            "json": lambda self: {"response": "{invalid"},
        },
    )()
    client.post.return_value = response

    with (
        patch("modules.hunter.config.MODEL_STAGE1", "synthetic-local-model"),
        patch("modules.hunter.config.OLLAMA_URL", "http://ollama.example.test/api/generate"),
        patch("modules.hunter.asyncio.sleep", new=AsyncMock()),
        pytest.raises(hunter.LLMResponseError),
    ):
        await hunter._ollama(client, "synthetic prompt", stage=1)

    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_stage1_keyword_filter_avoids_llm_call_for_obvious_mismatch():
    client = AsyncMock()
    with patch("modules.hunter._llm", new=AsyncMock()) as llm:
        relevant = await hunter._stage1(
            client,
            {"title": "Sales Manager", "description": "Call-center operations"},
        )

    assert relevant is False
    llm.assert_not_awaited()


@pytest.mark.asyncio
async def test_duplicate_unpersisted_vacancy_is_not_evaluated_twice(db, monkeypatch):
    from modules.sources import BaseSource, Vacancy, register_source

    class DuplicateSource(BaseSource):
        SOURCE_KEY = "duplicate-cycle-test"

        async def fetch_vacancies(self, query, page=0, per_page=50, **extra_params):
            vacancy = Vacancy(
                id="duplicate-cycle-id",
                source="duplicate-cycle-test",
                title="Synthetic SRE",
                employer="Synthetic Corp",
                url="https://example.test/jobs/duplicate",
            )
            return [vacancy, vacancy]

    register_source(DuplicateSource)
    stage1 = AsyncMock(side_effect=hunter.LLMResponseError("synthetic provider outage"))
    monkeypatch.setattr(hunter.config, "MAX_VACANCIES_PER_CYCLE", 10)
    with (
        patch("modules.hunter._stage1", new=stage1),
        patch("modules.hunter._fetch_resume_text", new=AsyncMock(return_value="")),
    ):
        assert await hunter.harvest_all_sources(db, sources=["duplicate-cycle-test"]) == 0

    assert stage1.await_count == 1
    assert db.is_seen("duplicate-cycle-id") is False


@pytest.mark.asyncio
async def test_stage2_skips_cover_letter_until_explicitly_requested():
    client = AsyncMock()
    mock_llm = AsyncMock(return_value={
        "score": 8,
        "verdict": "Synthetic relevance verdict",
        "cover_letter": "Unrequested generated letter",
    })
    with patch("modules.hunter._llm", new=mock_llm):
        result = await hunter._stage2(
            client,
            {"title": "Synthetic SRE", "description": "Linux and Kubernetes"},
            resume="Synthetic resume",
            generate_cover_letter=False,
        )

    prompt = mock_llm.call_args.args[1]
    assert '"generate_cover_letter": false' in prompt
    assert result["score"] == 8
    assert result["cover_letter"] == ""
