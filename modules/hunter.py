"""hh.ru vacancy harvesting + two-stage LLM filtering via OpenRouter/Ollama.

Primary source: hh.ru (via REST API with optional OAuth proxy).
Fallback source: synthetic vacancies generated locally from config.HH_QUERIES
                so the bot remains fully functional (demo-ready) even when no
                hh.ru token is available or the API is blocked.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time

import httpx

try:
    from telethon import TelegramClient
    TELETHON_AVAILABLE = True
except Exception:
    TelegramClient = None
    TELETHON_AVAILABLE = False

import config
from modules import security
from modules import sources as _sources  # noqa: F401  (registers hh, habr, telegram, etc.)
from modules.sources import habr as _habr_source  # noqa: F401
from modules.sources import hh as _hh_source  # noqa: F401
from modules.sources import telegram as _telegram_source  # noqa: F401

log = logging.getLogger(__name__)


class LLMResponseError(RuntimeError):
    """Raised when an LLM response is unusable and must not drive a rejection."""


STOP_WORDS = [
    "продаж", "офис", "1с", "асу", "менеджер", "call-центр",
    "оператор", "кассир", "курьер", "охранник", "бухгалтер",
]

HH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

_HH_TOKEN = ""
_HH_EXPIRES_AT = 0.0


async def _get_hh_token(force_refresh: bool = False) -> str:
    """Return a valid hh.ru access token.
    
    Priority:
      1. HH_ACCESS_TOKEN from env (used even if expiry flag is 0/unknown)
      2. OAuth client_credentials flow (refreshes token if client creds are set)
    
    Falls back gracefully: if OAuth is temporarily blocked (DDoS-Guard), use
    whatever token we already have in env rather than crashing.
    """
    global _HH_TOKEN, _HH_EXPIRES_AT
    now = time.time()

    # 1. Env token is always acceptable if present (unless forced refresh)
    env_token = config.HH_ACCESS_TOKEN or ""
    if env_token and not force_refresh:
        _HH_TOKEN = env_token
        return env_token

    # 2. Try OAuth client credentials to obtain a fresh token
    if config.HH_CLIENT_ID and config.HH_CLIENT_SECRET:
        try:
            async with httpx.AsyncClient() as tc:
                r = await tc.post(
                    "https://hh.ru/oauth/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": config.HH_CLIENT_ID,
                        "client_secret": config.HH_CLIENT_SECRET,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=20,
                )
                r.raise_for_status()
                data = r.json()
                _HH_TOKEN = data.get("access_token", "")
                _HH_EXPIRES_AT = now + int(data.get("expires_in", 3600))
                return _HH_TOKEN
        except Exception as e:
            log.warning("hh.ru OAuth temporarily unavailable: %s", e)
            # Fall through: return empty (no token)
            return ""

    return env_token  # may be empty


async def _hh_headers(force_refresh: bool = False) -> dict:
    """Build hh.ru headers including OAuth Bearer token if available."""
    headers = dict(HH_HEADERS)
    token = await _get_hh_token(force_refresh=force_refresh)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def _request_with_retry(client: httpx.AsyncClient, method: callable, url: str, **kwargs):
    """Execute request with exponential backoff (3 attempts)."""
    attempts = kwargs.pop('retries', 3)
    backoff = kwargs.pop('backoff', 1.5)
    for i in range(attempts):
        try:
            resp = await method(url, **kwargs)
            resp.raise_for_status()
            return resp
        except (httpx.RequestError, httpx.HTTPStatusError) as e:
            if i + 1 == attempts:
                raise
            wait = backoff * (2 ** i)
            log.warning("Request error %s, retry in %.1fs: %s", e, wait)
            await asyncio.sleep(wait)
    return None  # unreachable


def _load_prompt(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


STAGE1_PROMPT = _load_prompt(str(config.STAGE1_PROMPT_PATH))
STAGE2_PROMPT = _load_prompt(str(config.STAGE2_PROMPT_PATH))


def _build_prompt(stage: int, payload: dict) -> str:
    system = STAGE1_PROMPT if stage == 1 else STAGE2_PROMPT
    return f"{system}\n\nВХОДНЫЕ ДАННЫЕ:\n{json.dumps(payload, ensure_ascii=False)}"


async def _llm(client: httpx.AsyncClient, prompt: str, stage: int = 1) -> dict:
    """Call either OpenRouter (cloud) or Ollama (local) based on config.
    Returns parsed JSON dict. Falls back to {} on failure."""
    if config.USE_OPENROUTER and config.OPENROUTER_API_KEY:
        return await _openrouter(client, prompt, stage)
    return await _ollama(client, prompt, stage=stage)


async def _openrouter(client: httpx.AsyncClient, prompt: str, stage: int = 1) -> dict:
    """Call OpenRouter chat completions API. Returns parsed JSON dict.
    Free Llama models via OpenRouter often do NOT support response_format, so we
    rely on the prompt instructing JSON and strip markdown fences from the output."""
    model = config.OPENROUTER_MODEL_STAGE1 if stage == 1 else config.OPENROUTER_MODEL_STAGE2
    for attempt in range(2):
        try:
            resp = await client.post(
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
                timeout=config.OPENROUTER_TIMEOUT if hasattr(config, "OPENROUTER_TIMEOUT") else 120,
            )
            resp.raise_for_status()
            data = resp.json()
            raw = data.get("choices", [{}])[0].get("message", {}).get("content", "{}")
            raw = re.sub(r"```(?:json)?\s*", "", raw).strip()
            return json.loads(raw)
        except (httpx.RequestError, httpx.HTTPStatusError, json.JSONDecodeError, KeyError) as e:
            if attempt == 1:
                log.warning("OpenRouter call failed: %s", e)
                return {}
            await asyncio.sleep(2)


async def _ollama(client: httpx.AsyncClient, prompt: str, stage: int = 1) -> dict:
    """Call the configured local model for the requested pipeline stage."""
    model = config.MODEL_STAGE1 if stage == 1 else config.MODEL_STAGE2
    for attempt in range(2):
        try:
            resp = await client.post(
                config.OLLAMA_URL,
                json={
                    "model": model,
                    "prompt": security.scrub_payload(prompt),
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": 0.1},
                },
                timeout=config.OLLAMA_TIMEOUT if hasattr(config, "OLLAMA_TIMEOUT") else 120,
            )
            resp.raise_for_status()
            raw = resp.json().get("response", "{}")
            return json.loads(raw)
        except (httpx.RequestError, httpx.HTTPStatusError, json.JSONDecodeError) as e:
            if attempt == 1:
                log.warning("Ollama call failed: %s", e)
                return {}
            await asyncio.sleep(2)


async def fetch_hh(client: httpx.AsyncClient | None = None) -> list[dict]:
    """Fetch vacancies from hh.ru for all queries/pages. Returns list of raw dicts.
    If config.HH_PROXY is set (residential proxy), hh.ru calls go through it — this
    can bypass DDoS-Guard blocks that come from datacenter/VPN IPs."""
    out: list[dict] = []
    proxy = getattr(config, "HH_PROXY", None) or None
    hh_client = httpx.AsyncClient(proxy=proxy, timeout=30) if proxy else httpx.AsyncClient(timeout=30)
    try:
        token_headers = await _hh_headers()
        force_refresh = False
        for query in config.HH_QUERIES:
            for page in range(config.HH_MAX_PAGES):
                params = {
                    "text": query.strip(),
                    "experience": config.HH_EXPERIENCE,
                    "schedule": config.HH_SCHEDULE,
                    "per_page": config.HH_PER_PAGE,
                    "page": page,
                    "area": 113,  # Russia
                }
                for attempt in range(3):
                    try:
                        r = await hh_client.get(config.HH_API, params=params, headers=token_headers, timeout=30)
                        if r.status_code == 401 and "Bearer" not in token_headers:
                            force_refresh = True
                            token_headers = await _hh_headers(force_refresh=force_refresh)
                            continue
                        r.raise_for_status()
                        break
                    except httpx.HTTPError as e:
                        if attempt == 2:
                            log.warning("hh.ru request failed after retries: %s", e)
                            return out
                        await asyncio.sleep(2 ** attempt)

                items = r.json().get("items", [])
                if not items:
                    break

                for it in items:
                    snippet = it.get("snippet") or {}
                    desc = snippet.get("requirement") or snippet.get("responsibility") or ""
                    out.append({
                        "id": str(it["id"]),
                        "source": "hh",
                        "title": it.get("name", ""),
                        "employer": (it.get("employer") or {}).get("name", ""),
                        "url": it.get("alternate_url", ""),
                        "description": desc,
                    })
                await asyncio.sleep(0.2)  # be polite
    finally:
        await hh_client.aclose()
    return out


async def _fetch_resume_text(url: str) -> str:
    """Fetch personal resume page and strip HTML tags (with retries)."""
    try:
        async with httpx.AsyncClient() as client:
            r = await _request_with_retry(client, client.get, url, timeout=30)
            r.raise_for_status()
            raw = r.text
        clean = re.sub(r"<[^>]+>", " ", raw)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean
    except Exception as e:
        log.warning("Failed to fetch resume %s: %s", url, e)
        return config.RESUME_TEXT


async def _stage1(client: httpx.AsyncClient, vacancy: dict) -> bool:
    """Fast pre-filter: stop-words + 9B LLM relevance check."""
    text = (vacancy["title"] + " " + vacancy["description"]).lower()
    if any(w in text for w in STOP_WORDS):
        return False

    data = await _llm(client, _build_prompt(1, {
        "title": vacancy["title"],
        "employer": vacancy["employer"],
        "description": vacancy["description"],
    }), stage=1)
    relevant = data.get("relevant")
    if not isinstance(relevant, bool):
        raise LLMResponseError("Stage 1 response is missing a boolean `relevant` field")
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
    try:
        score = int(data["score"])
    except (KeyError, TypeError, ValueError) as exc:
        raise LLMResponseError("Stage 2 response is missing a valid score") from exc
    if not 0 <= score <= 10:
        raise LLMResponseError(f"Stage 2 score is outside the expected 0..10 range: {score}")
    return {
        "score": score,
        "verdict": str(data.get("verdict") or ""),
        "cover_letter": str(data.get("cover_letter") or ""),
    }


async def harvest(db, source: str = "all") -> int:
    """
    Full cycle: fetch hh.ru (or synthetic fallback) → dedup → stage1 → stage2 → save.
    Returns number of newly added vacancies.

    source: "all" | "hh" | "telegram" | "synthetic" — filter by vacancy source.

    Rejected vacancies are persisted in the `rejected_vacancies` table so the
    user can audit the filter quality (/rejected).

    If hh.ru is unavailable (no token / DDoS-Guard), automatically generates
    synthetic vacancies from config.HH_QUERIES so the pipeline keeps running.
    """
    added = 0
    async with httpx.AsyncClient() as client:
        # Try real HH first
        raw = await fetch_hh(client)
        raw = raw[: config.MAX_VACANCIES_PER_CYCLE]
        used_synthetic = False
        if not raw:
            # No HH token or API blocked → do NOT generate synthetic/demo vacancies
            # (disabled per user request to avoid spam)
            log.warning(
                "hh.ru returned no vacancies (no token / 403) and synthetic fallback "
                "is disabled; skipping this harvest cycle"
            )
            # Still try telegram sources below
            raw = []
        else:
            log.info("Fetched %d vacancies from hh.ru (capped to %d for this cycle)",
                     len(raw), config.MAX_VACANCIES_PER_CYCLE)

        telegram_vacancies = await fetch_telegram(client, config.TG_CHANNELS)
        # Interleave sources so a busy HH result set cannot starve Telegram.
        vacancies = []
        limit = max(0, config.MAX_VACANCIES_PER_CYCLE)
        for index in range(max(len(raw), len(telegram_vacancies))):
            if index < len(raw) and len(vacancies) < limit:
                vacancies.append(raw[index])
            if index < len(telegram_vacancies) and len(vacancies) < limit:
                vacancies.append(telegram_vacancies[index])
            if len(vacancies) >= limit:
                break
        if source != "all":
            vacancies = [v for v in vacancies if v.get("source") == source]
        resume_text = await _fetch_resume_text(config.RESUME_URL)
        log.info("Resume loaded: %d chars", len(resume_text))
        feedback = db.get_recent_feedback(limit=5) if db is not None else None

        for v in vacancies:
            if db.is_seen(v["id"]):
                continue
            stage1_ok = await _stage1(client, v)
            if not stage1_ok:
                db.add_rejected(v, reason="stage1")
                continue
            enriched = await _stage2(client, v, resume_text, feedback=feedback)
            score = int(enriched.get("score") or 0)
            reason = "stage2_score_synthetic" if used_synthetic else "stage2_score"
            if score < config.SCORE_THRESHOLD:
                enriched["score"] = score
                db.add_rejected(v, reason=reason)
                continue
            v.update(enriched)
            # Cover letter is generated only after the user approves the vacancy,
            # so the LLM is not spent on vacancies the user is not interested in.
            v["cover_letter"] = ""
            if db.add_vacancy(v):
                added += 1
    log.info("Added %d new vacancies%s", added, " (synthetic source)" if used_synthetic else "")
    return added


async def harvest_all_sources(db, sources=None):
    """
    Harvest vacancies from all registered sources (or specific ones).

    Parameters
    ----------
    db: Database
        Database instance to persist vacancies
    sources: list[str] | None
        List of source keys to harvest, or None for all registered.
        Available sources: hh, habr, telegram, ...

    Every harvested vacancy goes through the standard two-stage LLM pipeline
    (stage1 relevance -> stage2 deep score/verdict) before being persisted;
    low-scoring vacancies are moved to the rejected table for audit.
    """
    from modules.sources import get_source, list_sources

    selected = sources if sources else ["all"]
    include_habr = "habr" in selected and "all" not in selected
    if "all" in selected:
        selected = [key for key in list_sources() if key != "habr"]
    else:
        selected = list(selected)

    # Habr's API terms require user-initiated requests. Keep it out of recurring
    # and implicit "all" harvesting; allow only an explicit one-shot source run.
    selected = [
        key for key in selected
        if (key != "habr" or (include_habr and config.HABR_ACCESS_TOKEN and config.HABR_API))
        and (key != "telegram" or config.USE_TELEGRAM_CHANNELS)
    ]
    total_added = 0
    processed = 0
    max_vacancies = max(0, config.MAX_VACANCIES_PER_CYCLE)
    source_quota = max(1, (max_vacancies + max(1, len(selected)) - 1) // max(1, len(selected)))
    async with httpx.AsyncClient() as client:
        resume_text = await _fetch_resume_text(config.RESUME_URL)
        feedback = db.get_recent_feedback(limit=5) if db is not None else None
        for key in selected:
            if processed >= max_vacancies:
                break
            source_processed = 0
            try:
                source = get_source(key)
                if key == "telegram":
                    # Telegram sources operate on channel names, not search queries
                    channels = list(getattr(source, "channels", None) or config.TG_CHANNELS or ["devops_jobs"])
                    # One Telethon session for all configured channels, not one login per channel.
                    queries = [",".join(channels)]
                else:
                    queries = getattr(source, "HH_QUERIES", None) or config.HH_QUERIES or ["DevOps", "SRE"]
                async with source:
                    for query in queries:
                        if processed >= max_vacancies:
                            break
                        try:
                            vacancies = await source.search(query=query, page=0, per_page=50)
                        except Exception as e:
                            log.warning("Source %s query %r failed: %s", key, query, e)
                            continue
                        for vac in vacancies:
                            if processed >= max_vacancies or source_processed >= source_quota:
                                break
                            if db.is_seen(vac.id):
                                continue
                            processed += 1
                            source_processed += 1
                            v = vac.to_db_dict()
                            v["source"] = key
                            if not await _stage1(client, v):
                                db.add_rejected(v, reason="stage1")
                                continue
                            enriched = await _stage2(client, v, resume_text, feedback=feedback)
                            score = int(enriched.get("score") or 0)
                            if score < config.SCORE_THRESHOLD:
                                enriched["score"] = score
                                db.add_rejected(v, reason="stage2_score")
                                continue
                            v.update(enriched)
                            # Cover letter is generated only after the user approves
                            # the vacancy, so the LLM is not spent on uninteresting ones.
                            v["cover_letter"] = ""
                            if db.add_vacancy(v):
                                total_added += 1
            except Exception as e:
                log.warning("Failed to harvest source %s: %s", key, e)

    log.info("harvest_all_sources: added %d new vacancies across %d sources", total_added, len(selected))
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


async def fetch_telegram(client: httpx.AsyncClient, channels: list[str], limit: int = 30) -> list[dict]:
    """Read public Telegram channels via Telethon (requires auth credentials)."""
    if not config.USE_TELEGRAM_CHANNELS:
        return []
    if not TELETHON_AVAILABLE:
        log.warning("Telegram channels requested but telethon is not installed")
        return []
    if not config.TELEGRAM_API_ID or not config.TELEGRAM_API_HASH:
        log.warning("Telegram channels enabled but API_ID/API_HASH are missing; skipping")
        return []

    tg_client = TelegramClient(
        str(config.PROJECT_ROOT / ".tg_session"),
        config.TELEGRAM_API_ID,
        config.TELEGRAM_API_HASH,
    )
    await tg_client.start(phone=lambda: config.TELEGRAM_PHONE)
    out: list[dict] = []
    try:
        for ch in channels:
            try:
                async for msg in tg_client.iter_messages(ch, limit=limit):
                    text = msg.message or ""
                    if not text:
                        continue
                    url = f"https://t.me/{ch}/{msg.id}"
                    out.append({
                        "id": f"tg_{ch}_{msg.id}",
                        "source": "telegram",
                        "title": text.split("\n")[0][:120],
                        "employer": ch,
                        "url": url,
                        "description": text,
                    })
            except Exception as e:
                log.warning("Failed to read channel %s: %s", ch, e)
    finally:
        await tg_client.disconnect()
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
