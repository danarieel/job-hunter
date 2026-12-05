"""Configuration for the job-hunter AI Career Agent."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent

# ── LLM / Ollama ──────────────────────────────────────────────
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))
# Both stages currently use qwen3.5:9b per project requirement
MODEL_STAGE1 = os.getenv("MODEL_STAGE1", "qwen3.5:9b")
MODEL_STAGE2 = os.getenv("MODEL_STAGE2", "qwen3.5:9b")

# ── Database ────────────────────────────────────────────────────
DB_PATH_RAW = Path(os.getenv("DB_PATH", "job_hunter.sqlite")).expanduser()
DB_PATH = str(DB_PATH_RAW if DB_PATH_RAW.is_absolute() else (PROJECT_ROOT / DB_PATH_RAW).resolve())
TELEGRAM_SESSION_PATH = os.getenv(
    "TELEGRAM_SESSION_PATH", str(Path(DB_PATH).parent / ".tg_session")
)

# ── hh.ru API ───────────────────────────────────────────────────
HH_API = os.getenv("HH_API", "https://api.hh.ru/vacancies")

# ── Habr Career API (requires an activated OAuth application) ─────
HABR_API = os.getenv("HABR_API", "").rstrip("/")
HABR_ACCESS_TOKEN = os.getenv("HABR_ACCESS_TOKEN", "")

# OAuth2 Client Credentials (ваше приложение #20181)
HH_CLIENT_ID = os.getenv("HH_CLIENT_ID", "")
HH_CLIENT_SECRET = os.getenv("HH_CLIENT_SECRET", "")
HH_ACCESS_TOKEN = os.getenv("HH_ACCESS_TOKEN", "")
# Unix timestamp когда токен истекает (0 = не задан / нужно обновить)
HH_TOKEN_EXPIRES_AT = int(os.getenv("HH_TOKEN_EXPIRES_AT", "0") or "0")

HH_QUERIES = os.getenv(
    "HH_QUERIES",
    "SRE,Infrastructure Engineer,Linux SysAdmin,DevOps remote,DevOps,Platform Engineer",
).split(",")

HH_EXPERIENCE = os.getenv("HH_EXPERIENCE", "between1And3")
HH_SCHEDULE = os.getenv("HH_SCHEDULE", "remote")
HH_PER_PAGE = int(os.getenv("HH_PER_PAGE", "100"))
HH_MAX_PAGES = int(os.getenv("HH_MAX_PAGES", "3"))

# ── Telegram ─────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
# Optional proxy for Telegram Bot API traffic (e.g. http://user:pass@host:port
# or socks5://host:port) when api.telegram.org is blocked/slow from your host.
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "")

# ── Score / Filter ───────────────────────────────────────────────
SCORE_THRESHOLD = int(os.getenv("SCORE_THRESHOLD", "7"))

# ── Resume ───────────────────────────────────────────────────────
RESUME_URL = os.getenv("RESUME_URL", "https://danarieel.github.io")
RESUME_TEXT = os.getenv(
    "RESUME_TEXT",
    "Vitaly Vasilchenko — L2 Support & Operations, moving to Infrastructure & AI Ops. "
    "Remote. Linux, Docker, PostgreSQL, Grafana, Python, n8n, Ollama. "
    "Fintech / Web3 / SOC background. SQL, Bash, Git, CI/CD. English B2.",
)

# ── OpenRouter (cloud LLM alternative to local Ollama) ─────────────
USE_OPENROUTER = os.getenv("USE_OPENROUTER", "true").lower() in ("1", "true", "yes")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL_STAGE1 = os.getenv("OPENROUTER_MODEL_STAGE1", "nvidia/nemotron-3.5-lightning:free")
OPENROUTER_MODEL_STAGE2 = os.getenv("OPENROUTER_MODEL_STAGE2", "nvidia/nemotron-3.5-lightning:free")
OPENROUTER_TIMEOUT = int(os.getenv("OPENROUTER_TIMEOUT", "300"))

# ── Telegram channels to follow (comma‑separated, no @) ─────────
TG_CHANNELS = os.getenv(
    "TG_CHANNELS",
    "devops_jobs,cryptoheadhunter,rabota_cryptos,cryptojobslist,job_web3,"
    "workingincrypto,opento_crypto,cryptovakansii,jobforjunior,"
    "it_vakansii_jobs,rabota_kripta,vakansii_it",
).split(",")

# Optional Telegram source (requires Telethon credentials)
USE_TELEGRAM_CHANNELS = os.getenv("USE_TELEGRAM_CHANNELS", "false").lower() in ("1", "true", "yes")
TELEGRAM_API_ID = int(os.getenv("TELEGRAM_API_ID", "0") or "0")
TELEGRAM_API_HASH = os.getenv("TELEGRAM_API_HASH", "")
TELEGRAM_PHONE = os.getenv("TELEGRAM_PHONE", "")

HARVEST_INTERVAL = int(os.getenv("HARVEST_INTERVAL", "900"))

# Max vacancies to process in one harvest cycle (prevent OOM / long runs)
MAX_VACANCIES_PER_CYCLE = int(os.getenv("MAX_VACANCIES_PER_CYCLE", "20"))

# Optional HTTP proxy for hh.ru only (e.g. residential proxy to bypass DDoS-Guard)
HH_PROXY = os.getenv("HH_PROXY", "")  # e.g. http://user:pass@proxy:port

# ── Prompt files (relative to project root) ──────────────────────
STAGE1_PROMPT_PATH = PROJECT_ROOT / "modules" / "prompts" / "stage1_9b.md"
STAGE2_PROMPT_PATH = PROJECT_ROOT / "modules" / "prompts" / "stage2_9b.md"