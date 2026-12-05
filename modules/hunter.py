"""hh.ru vacancy harvesting + two-stage LLM filtering via OpenRouter/Ollama.

Primary source: hh.ru (via REST API with optional OAuth proxy).
Fallback source: synthetic vacancies generated locally from config.HH_QUERIES
                so the bot remains fully functional (demo-ready) even when no
                hh.ru token is available or the API is blocked.
"""
from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import logging
import random
import re
from urllib.parse import urlsplit

import httpx

import config
from modules import security
from modules import sources as _sources  # noqa: F401  (registers all source adapters)

log = logging.getLogger(__name__)


class LLMResponseError(RuntimeError):
    """Raised when an LLM provider fails or returns an invalid response."""


STOP_WORDS = [
    "продаж", "офис", "1с", "асу", "менеджер", "call-центр",
    "оператор", "кассир", "курьер", "охранник", "бухгалтер",
]

def _load_prompt(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


STAGE1_PROMPT = _load_prompt(str(config.STAGE1_PROMPT_PATH))
STAGE2_PROMPT = _load_prompt(str(config.STAGE2_PROMPT_PATH))


def _build_prompt(stage: int, payload: dict) -> str:
    system = STAGE1_PROMPT if stage == 1 else STAGE2_PROMPT
    return f"{system}\n\nВХОДНЫЕ ДАННЫЕ:\n{json.dumps(payload, ensure_ascii=False)}"


async def _llm(client: httpx.AsyncClient, prompt: str, stage: int = 1) -> dict:
    """Call the configured provider and require a valid JSON object response."""
    if config.USE_OPENROUTER:
        if not config.OPENROUTER_API_KEY:
            raise LLMResponseError("OpenRouter API key is not configured")
        return await _openrouter(client, prompt, stage)
    return await _ollama(client, prompt, stage)


async def _openrouter(client: httpx.AsyncClient, prompt: str, stage: int = 1) -> dict:
    """Call OpenRouter and validate the provider's response envelope and JSON."""
    model = config.OPENROUTER_MODEL_STAGE1 if stage == 1 else config.OPENROUTER_MODEL_STAGE2
    for attempt in range(2):
        try:
            response = await client.post(
                f"{config.OPENROUTER_BASE_URL}/chat/completions",
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "Return only a valid JSON object. Do not add markdown."},
                        {"role": "user", "content": security.scrub_payload(prompt)},
                    ],
                    "temperature": 0.1,
                    "stream": False,
                },
                headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"},
                timeout=config.OPENROUTER_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise LLMResponseError("OpenRouter returned a non-object response")
            choices = payload.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise LLMResponseError("OpenRouter response has no valid choices")
            message = choices[0].get("message")
            if not isinstance(message, dict) or not isinstance(message.get("content"), str):
                raise LLMResponseError("OpenRouter response has no text content")
            raw = re.sub(r"\u0060{3}(?:json)?\s*", "", message["content"]).strip()
            raw = re.sub(r"\s*\u0060{3}$", "", raw).strip()
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise LLMResponseError("OpenRouter response content is not a JSON object")
            return result
        except (httpx.RequestError, httpx.HTTPStatusError, json.JSONDecodeError, KeyError, TypeError) as exc:
            if attempt == 1:
                log.warning("OpenRouter request or response failed: %s", security.mask_text(str(exc)))
                raise LLMResponseError("OpenRouter request failed or returned invalid JSON") from exc
            await asyncio.sleep(2)
    raise LLMResponseError("OpenRouter request failed")


async def _ollama(client: httpx.AsyncClient, prompt: str, stage: int = 1) -> dict:
    """Call Ollama and validate its response envelope and generated JSON."""
    model = config.MODEL_STAGE1 if stage == 1 else config.MODEL_STAGE2
    for attempt in range(2):
        try:
            response = await client.post(
                config.OLLAMA_URL,
                json={
                    "model": model,
                    "prompt": security.scrub_payload(prompt),
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": 0.1},
                },
                timeout=config.OLLAMA_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("response"), str):
                raise LLMResponseError("Ollama returned an invalid response envelope")
            result = json.loads(payload["response"])
            if not isinstance(result, dict):
                raise LLMResponseError("Ollama response content is not a JSON object")
            return result
        except (httpx.RequestError, httpx.HTTPStatusError, json.JSONDecodeError, KeyError, TypeError) as exc:
            if attempt == 1:
                log.warning("Ollama request or response failed: %s", security.mask_text(str(exc)))
                raise LLMResponseError("Ollama request failed or returned invalid JSON") from exc
            await asyncio.sleep(2)
    raise LLMResponseError("Ollama request failed")


async def _fetch_resume_text(url: str) -> str:
    """Fetch a public HTTPS resume page with redirect and response-size limits."""
    if not url:
        return config.RESUME_TEXT

    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").casefold()
        if (
            parsed.scheme.casefold() != "https"
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or hostname == "localhost"
            or hostname.endswith((".localhost", ".local"))
        ):
            raise ValueError("resume URL must be a public HTTPS URL without credentials")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError("resume URL must not target a private or reserved IP address")

        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            for attempt in range(3):
                try:
                    async with client.stream("GET", url) as response:
                        response.raise_for_status()
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > 1_000_000:
                                raise ValueError("resume page exceeds the 1 MB response limit")
                        raw = bytes(content).decode(response.encoding or "utf-8", errors="replace")
                    break
                except (httpx.RequestError, httpx.HTTPStatusError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2**attempt)

        raw = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", raw)
        clean = re.sub(r"<[^>]+>", " ", raw)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean[:50_000]
    except Exception as exc:
        log.warning("Resume fetch failed: %s", security.mask_text(str(exc)))
        return config.RESUME_TEXT


async def _stage1(client: httpx.AsyncClient, vacancy: dict) -> bool:
    """Fast pre-filter: stop words followed by a strict LLM relevance result."""
    text = f"{vacancy.get('title', '')} {vacancy.get('description', '')}".lower()
    if any(word in text for word in STOP_WORDS):
        return False

    data = await _llm(
        client,
        _build_prompt(
            1,
            {
                "title": vacancy.get("title", ""),
                "employer": vacancy.get("employer", ""),
                "description": vacancy.get("description", ""),
            },
        ),
        stage=1,
    )
    relevant = data.get("relevant")
    if not isinstance(relevant, bool):
        raise LLMResponseError("Stage 1 response is missing a boolean relevant field")
    return relevant


def _detect_vacancy_language(vacancy: dict) -> str:
    """Detect the language of the vacancy text: Cyrillic -> 'ru', otherwise 'en'."""
    text = " ".join(
        str(v or "") for v in (vacancy.get("title"), vacancy.get("description"))
    ).lower()
    if not text.strip():
        return "ru"
    cyrillic = sum(1 for ch in text if ("а" <= ch <= "я") or ch == "ё")
    latin = sum(1 for ch in text if ch.isalpha() and ch.isascii())
    if cyrillic > 0:
        return "ru"
    return "en" if latin > 0 else "ru"


async def _stage2(
    client: httpx.AsyncClient,
    vacancy: dict,
    resume: str | None = None,
    feedback: list[str] | None = None,
) -> dict:
    """Deep evaluation: score + verdict + cover letter. Injects user feedback as in-context learning.

    The cover letter is always written in the language of the vacancy itself
    (detected from title/description). The prompt receives the maximum context
    available (title, employer, full description, url, salary/stack metadata)
    plus instructions to ignore employer "trap" phrases that reveal whether the
    candidate already read the posting.
    """
    vacancy_lang = _detect_vacancy_language(vacancy)
    payload = {
        "resume": resume if resume is not None else config.RESUME_TEXT,
        "title": vacancy.get("title") or "",
        "employer": vacancy.get("employer") or "",
        "description": vacancy.get("description") or "",
        "url": vacancy.get("url") or "",
        "language": vacancy_lang,
    }
    for key in ("salary_min", "salary_max", "currency", "location", "remote", "experience", "skills"):
        if key in vacancy and vacancy.get(key) is not None:
            payload[key] = vacancy[key]
    prompt = _build_prompt(2, payload)

    lang_word = "русском" if vacancy_lang == "ru" else "английском"
    prompt += (
        f"\n\nЯЗЫК ОБЪЕКТА: сопроводительное письмо (и вердикт) должно быть полностью "
        f"написано на языке вакансии (это {lang_word} языке, определено по входным данным выше)."
    )
    prompt += (
        "\n\nЛОВУШКИ В ТЕКСТЕ ВАКАНСИИ: в объявлениях работодатели могут использовать "
        "специфические формулировки или фразы, которые могут указывать на то, что кандидат "
        "(или его резюме/портфолио) уже известны работодателю. Оценивай релевантность "
        "обычным образом: такие формулировки не должны влиять на решение о релевантности, "
        "если только они сами по себе не свидетельствуют о реальном соответствии."
    )
    if feedback:
        fb_lines = "\n".join(f"- {c}" for c in feedback)
        prompt += (
            f"\n\nУЧЁТ ОТЗЫВОВ ПОЛЬЗОВАТЕЛЯ: пользователь отклонил похожие вакансии."
            f" При оценке этого кандидата используй эти замечания для коррекции решения."
            f" Отклики пользователя: {fb_lines}"
        )
    data = await _llm(client, prompt, stage=2)
    score_value = data.get("score")
    if isinstance(score_value, bool):
        raise LLMResponseError("Stage 2 response contains an invalid score")
    try:
        score = int(score_value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise LLMResponseError("Stage 2 response is missing a numeric score") from exc
    if not 1 <= score <= 10:
        raise LLMResponseError("Stage 2 score must be between 1 and 10")

    verdict = data.get("verdict")
    cover_letter = data.get("cover_letter", "")
    if not isinstance(verdict, str) or not isinstance(cover_letter, str):
        raise LLMResponseError("Stage 2 response contains invalid text fields")
    return {
        "score": score,
        "verdict": verdict,
        "cover_letter": cover_letter,
    }


async def harvest(db, source: str = "all") -> int:
    """Compatibility wrapper that routes every harvest through source adapters."""
    selected = None if source == "all" else [source]
    return await harvest_all_sources(db, sources=selected)


async def harvest_all_sources(db, sources=None):
    """Harvest from configured adapters, excluding unconfigured opt-in sources."""
    from modules.sources import get_source, list_sources

    explicit_sources = sources is not None and "all" not in sources
    selected = list(sources) if sources else list_sources()
    if "all" in selected:
        selected = list_sources()

    if "habr" in selected:
        if not explicit_sources:
            selected.remove("habr")
            log.info("Habr Career is explicit-only and was excluded from the default harvest")
        elif not (config.HABR_API and config.HABR_API_TOKEN):
            selected.remove("habr")
            log.warning("Habr Career was requested but HABR_API/HABR_API_TOKEN are not configured")

    if "telegram" in selected:
        if not config.USE_TELEGRAM_CHANNELS:
            selected.remove("telegram")
            log.info("Telegram channel collection is disabled")
        elif not (config.TELEGRAM_API_ID and config.TELEGRAM_API_HASH):
            selected.remove("telegram")
            log.warning("Telegram source was requested but API credentials are incomplete")

    total_added = 0
    processed = 0
    async with httpx.AsyncClient() as client:
        resume_text = await _fetch_resume_text(config.RESUME_URL) if config.RESUME_URL else config.RESUME_TEXT
        feedback = db.get_recent_feedback(limit=5) if db is not None else None
        for key in selected:
            if processed >= config.MAX_VACANCIES_PER_CYCLE:
                break
            try:
                source = get_source(key)
                if key == "telegram":
                    queries = list(source.channels)
                else:
                    queries = list(config.HH_QUERIES or ["DevOps", "SRE"])
                async with source:
                    for query in queries:
                        if processed >= config.MAX_VACANCIES_PER_CYCLE:
                            break
                        try:
                            vacancies = await source.search(query=query, page=0, per_page=50)
                        except Exception as exc:
                            log.warning(
                                "Source %s query %r failed: %s",
                                key,
                                query,
                                security.mask_text(str(exc)),
                            )
                            continue
                        for vacancy in vacancies:
                            if processed >= config.MAX_VACANCIES_PER_CYCLE:
                                break
                            processed += 1
                            if db.is_seen(vacancy.id):
                                continue
                            vacancy_data = vacancy.to_db_dict()
                            vacancy_data["source"] = key
                            try:
                                if not await _stage1(client, vacancy_data):
                                    db.add_rejected(vacancy_data, reason="stage1")
                                    continue
                                enriched = await _stage2(
                                    client,
                                    vacancy_data,
                                    resume_text,
                                    feedback=feedback,
                                )
                                score = int(enriched.get("score") or 0)
                            except (LLMResponseError, ValueError, TypeError) as exc:
                                log.warning(
                                    "Deferring vacancy %s after invalid LLM response: %s",
                                    security.mask_text(vacancy.id),
                                    security.mask_text(str(exc)),
                                )
                                continue
                            if score < config.SCORE_THRESHOLD:
                                enriched["score"] = score
                                db.add_rejected(vacancy_data, reason="stage2_score")
                                continue
                            vacancy_data.update(enriched)
                            vacancy_data["cover_letter"] = ""
                            if db.add_vacancy(vacancy_data):
                                total_added += 1
            except Exception as exc:
                log.warning(
                    "Failed to harvest source %s: %s",
                    key,
                    security.mask_text(str(exc)),
                )

    log.info(
        "harvest_all_sources: processed %d vacancies and added %d across %d sources",
        processed,
        total_added,
        len(selected),
    )
    return total_added


# ── Offline / synthetic vacancy source (works without hh.ru API) ──────────
#
# When the hh.ru token is missing (or the API is blocked by DDoS-Guard), the
# bot has nothing to harvest. This generator produces realistic, self-contained
# vacancies derived from HH_QUERIES so the whole stage1 → stage2 → Telegram
# pipeline can be exercised end-to-end without any external job board. These
# rows are tagged source="synthetic" and carry a stable id so dedup still works.
_SYNTHETIC_TEMPLATES = [
    {
        "title": "{query} (remote)",
        "employer": "Nimbus Cloud",
        "description": (
            "Remote {query} role. Must-have: Linux, Docker, Bash, Git, CI/CD. "
            "Nice-to-have: PostgreSQL, Grafana, Python automation. "
            "Experience with monitoring and incident response required."
        ),
    },
    {
        "title": "Senior {query} Engineer",
        "employer": "Helix Systems",
        "description": (
            "We are hiring a {query} to own our infrastructure. Stack: Linux, "
            "Docker, PostgreSQL, Grafana, Python. You will build CI/CD pipelines "
            "and improve observability. On-call rotation, remote-first team."
        ),
    },
    {
        "title": "{query} / SRE",
        "employer": "Orbital Tech",
        "description": (
            "Join our SRE team as {query}. Requirements: strong Linux, Docker, "
            "networking, SQL, scripting. Bonus: Kubernetes, Terraform, AWS. "
            "English B2+. Fully remote."
        ),
    },
    {
        "title": "Lead {query}",
        "employer": "Vertex Ops",
        "description": (
            "Leadership {query} role. Deep knowledge of Linux, Docker, "
            "PostgreSQL, Grafana, Bash, Git, CI/CD and Python automation. "
            "You will mentor engineers and drive reliability. Remote only."
        ),
    },
]


def generate_synthetic_vacancies(
    queries: list[str] | None = None,
    per_query: int = 1,
    seed: int | None = None,
) -> list[dict]:
    """Create realistic vacancies without any external API.

    Useful as a fallback when hh.ru is unavailable (no token / DDoS-Guard).
    Ids are stable per (query, template index) so deduplication keeps working
    across runs — bump ``seed`` to generate a fresh batch.
    """
    if queries is None:
        queries = [q.strip() for q in config.HH_QUERIES if q.strip()]
    if not queries:
        queries = ["DevOps", "SRE", "Infrastructure Engineer"]
    rng = random.Random(seed)
    out: list[dict] = []
    for query in queries:
        for i in range(per_query):
            tpl = _SYNTHETIC_TEMPLATES[(queries.index(query) + i) % len(_SYNTHETIC_TEMPLATES)]
            suffix = "" if seed is None else f"_{seed}"
            out.append({
                "id": f"synth_{re.sub(r'[^a-z0-9]+', '-', query.lower())}_{i}{suffix}",
                "source": "synthetic",
                "title": tpl["title"].format(query=query),
                "employer": tpl["employer"],
                "url": "",
                "description": tpl["description"].format(query=query),
            })
    rng.shuffle(out)
    return out


def _build_chat_prompt(question: str, vacancies: list[dict]) -> str:
    """Build a chat prompt for the AI assistant with vacancy context."""
    vids = json.dumps(vacancies[:10], ensure_ascii=False)[:3500]
    return (
        "Ты — карьерный ассистент-консультант. Пользователь задаёт вопрос о вакансиях.\n"
        f"Вопрос: {question}\n"
        f"Доступные вакансии (id, source, title, employer, url, description): {vids}\n"
        "Ответь кратко (2–5 предложений), по делу, на русском. "
        "Если подходят вакансии — укажи их id/ссылки. "
        "Используй только данные из вакансий и резюме. Не выдумывай. "
        "Не отвечай длиннее 150 слов."
    )


async def chat_answer(
    client: httpx.AsyncClient,
    question: str,
    vacancies: list[dict] | None = None,
) -> str:
    """Answer a user's question about vacancies using the LLM with context.

    Returns a plain-text answer (string), not JSON. Falls back to a safe default.
    """
    vacs = vacancies or []
    prompt = _build_chat_prompt(question, vacs)
    data = await _llm(client, prompt, stage=2)
    answer = data.get("answer") or data.get("response") or data.get("text") or ""
    if not answer:
        # LLM may return non-JSON for chat; try to recover from raw fields
        answer = "Не удалось подготовить ответ."
    return answer
