"""Environment-backed application configuration."""
from __future__ import annotations

import os
from pathlib import Path


def _int_env(name: str, default: int, minimum: int | None = None) -> int:
    """Parse an integer environment variable and fail with a useful name."""
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be greater than or equal to {minimum}")
    return value


PROJECT_ROOT = Path(__file__).resolve().parent

# LLM / Ollama
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
MODEL_STAGE1 = os.getenv("MODEL_STAGE1", "qwen3.5:9b")
MODEL_STAGE2 = os.getenv("MODEL_STAGE2", "qwen3.5:9b")
OLLAMA_TIMEOUT = _int_env("OLLAMA_TIMEOUT", 300, minimum=1)

# Database
DB_PATH = os.getenv("DB_PATH", "job_hunter.sqlite")

# hh.ru API and OAuth
HH_API = os.getenv("HH_API", "https://api.hh.ru/vacancies")
HH_CLIENT_ID = os.getenv("HH_CLIENT_ID", "")
HH_CLIENT_SECRET = os.getenv("HH_CLIENT_SECRET", "")
HH_ACCESS_TOKEN = os.getenv("HH_ACCESS_TOKEN", "")
HH_TOKEN_EXPIRES_AT = _int_env("HH_TOKEN_EXPIRES_AT", 0, minimum=0)
HH_QUERIES = [
    query.strip()
    for query in os.getenv(
        "HH_QUERIES",
        "SRE,Infrastructure Engineer,Linux SysAdmin,DevOps remote,DevOps,Platform Engineer",
    ).split(",")
    if query.strip()
]
HH_EXPERIENCE = os.getenv("HH_EXPERIENCE", "between1And3")
HH_SCHEDULE = os.getenv("HH_SCHEDULE", "remote")
HH_PER_PAGE = _int_env("HH_PER_PAGE", 100, minimum=1)
HH_MAX_PAGES = _int_env("HH_MAX_PAGES", 3, minimum=1)
HH_PROXY = os.getenv("HH_PROXY", "")

# Habr Career is disabled unless an activated API application is configured.
HABR_API = os.getenv("HABR_API", "").rstrip("/")
HABR_API_TOKEN = os.getenv("HABR_API_TOKEN", "")

# Telegram bot
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "")

# Scoring and pipeline
SCORE_THRESHOLD = _int_env("SCORE_THRESHOLD", 7, minimum=1)
if SCORE_THRESHOLD > 10:
    raise ValueError("SCORE_THRESHOLD must not exceed 10")
HARVEST_INTERVAL = os.getenv("HARVEST_INTERVAL", "900")
MAX_VACANCIES_PER_CYCLE = _int_env("MAX_VACANCIES_PER_CYCLE", 20, minimum=1)

# Resume data must be supplied by the operator in an untracked .env file.
RESUME_URL = os.getenv("RESUME_URL", "")
RESUME_TEXT = os.getenv("RESUME_TEXT", "")

# OpenRouter
USE_OPENROUTER = os.getenv("USE_OPENROUTER", "true").lower() in ("1", "true", "yes")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
OPENROUTER_MODEL_STAGE1 = os.getenv("OPENROUTER_MODEL_STAGE1", "nvidia/nemotron-3.5-lightning:free")
OPENROUTER_MODEL_STAGE2 = os.getenv("OPENROUTER_MODEL_STAGE2", "nvidia/nemotron-3.5-lightning:free")
OPENROUTER_TIMEOUT = _int_env("OPENROUTER_TIMEOUT", 300, minimum=1)

# Optional Telegram channel source (requires Telethon API credentials and explicit opt-in).
TG_CHANNELS = [
    channel.strip().lstrip("@")
    for channel in os.getenv(
        "TG_CHANNELS",
        "devops_jobs,cryptoheadhunter,rabota_cryptos,cryptojobslist,job_web3,"
        "workingincrypto,opento_crypto,cryptovakansii,jobforjunior,"
        "it_vakansii_jobs,rabota_kripta,vakansii_it",
    ).split(",")
    if channel.strip()
]
USE_TELEGRAM_CHANNELS = os.getenv("USE_TELEGRAM_CHANNELS", "false").lower() in ("1", "true", "yes")
TELEGRAM_API_ID = _int_env("TELEGRAM_API_ID", 0, minimum=0)
TELEGRAM_API_HASH = os.getenv("TELEGRAM_API_HASH", "")
TELEGRAM_PHONE = os.getenv("TELEGRAM_PHONE", "")
TELEGRAM_SESSION_PATH = os.getenv("TELEGRAM_SESSION_PATH", str(PROJECT_ROOT / ".tg_session"))

# Prompt files
STAGE1_PROMPT_PATH = PROJECT_ROOT / "modules" / "prompts" / "stage1_9b.md"
STAGE2_PROMPT_PATH = PROJECT_ROOT / "modules" / "prompts" / "stage2_9b.md"
