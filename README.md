# Job Hunter

## Description

An adapter-based job discovery pipeline for infrastructure and software operations roles. It collects vacancies, evaluates them with a configured LLM provider, stores results in SQLite, and delivers shortlisted vacancies to one configured private Telegram chat.

The default collector is hh.ru. Telegram channel collection is optional and requires explicit configuration. Habr Career collection is disabled until a compliant non-persistent integration is implemented. The application does not fabricate vacancies when a source is unavailable. The `--demo` command uses synthetic fixtures in a temporary database.

## Stack

- Python 3.10+
- aiogram 3
- httpx and tenacity
- SQLite
- OpenRouter or local Ollama
- Optional Telethon session for Telegram channels
- Docker Compose

## Features

- Source adapters with rate limiting, retries, and a circuit breaker
- OAuth token refresh for hh.ru when client credentials are configured
- Opt-in Telegram channel collection using an existing authorized session
- Two-stage LLM evaluation with strict JSON validation
- Deferral of vacancies when an LLM provider is unavailable
- Atomic cross-table vacancy deduplication
- Telegram HTML escaping, validated source links, and private-chat owner authorization
- Secret and PII redaction before LLM requests and in diagnostic logs
- SQLite data and Telegram sessions stored outside the application image
- Non-root Docker containers and persistent named volumes

## Quick Start

1. Create a Telegram bot and obtain its token.
2. Obtain the numeric ID of the private Telegram chat that should receive notifications.
3. Create an OpenRouter API key, or configure local Ollama.
4. Configure the application:

```bash
git clone https://github.com/danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

5. Edit `.env`. At minimum, set:

```env
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
OPENROUTER_API_KEY=...
```

`TELEGRAM_CHAT_ID` must be a positive numeric ID for a private chat. The bot does not let arbitrary users claim the delivery destination through `/start`.

6. Start the application:

```bash
python main.py
```

OpenRouter is selected by default. The example uses the standard (not `:free`) Nemotron 3.5 Lightning endpoint; paid inference may incur charges. Check current model pricing and provider data policies before sending resume content. Do not send resumes, credentials, or other personal/confidential data to free endpoints: some free providers explicitly prohibit that use. If `USE_OPENROUTER=true` and the API key is missing, the application reports a configuration error; it does not silently switch providers.

## Environment

| Variable | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot API token |
| `TELEGRAM_CHAT_ID` | Positive numeric ID of the authorized private chat |
| `TELEGRAM_PROXY` | Optional proxy for Telegram Bot API |
| `USE_OPENROUTER` | Select OpenRouter when true, Ollama when false |
| `OPENROUTER_API_KEY` | OpenRouter credential |
| `OPENROUTER_BASE_URL` | OpenRouter-compatible API base URL |
| `OPENROUTER_MODEL_STAGE1` | Model used for relevance filtering |
| `OPENROUTER_MODEL_STAGE2` | Model used for vacancy evaluation |
| `OPENROUTER_TIMEOUT` | OpenRouter request timeout in seconds |
| `SCORE_THRESHOLD` | Minimum accepted LLM score, from 1 to 10 |
| `OLLAMA_URL` | Ollama `/api/generate` endpoint |
| `OLLAMA_TIMEOUT` | Local LLM request timeout in seconds |
| `MODEL_STAGE1`, `MODEL_STAGE2` | Local Ollama model names |
| `DB_PATH` | SQLite database path |
| `HARVEST_INTERVAL` | Harvest interval in seconds |
| `MAX_VACANCIES_PER_CYCLE` | Maximum vacancies processed per cycle |
| `HH_QUERIES` | Comma-separated hh.ru search terms |
| `HH_EXPERIENCE` | hh.ru experience filter |
| `HH_PER_PAGE`, `HH_MAX_PAGES` | hh.ru pagination limits |
| `HH_PROXY` | Optional proxy for hh.ru requests |
| `HH_TOKEN_EXPIRES_AT` | Expiry timestamp for a pre-issued hh.ru token |
| `HH_CLIENT_ID`, `HH_CLIENT_SECRET` | Optional hh.ru OAuth client credentials |
| `HH_ACCESS_TOKEN` | Optional pre-issued hh.ru access token |
| `RESUME_TEXT` | Resume text supplied directly |
| `RESUME_URL` | Optional public HTTPS resume page |
| `USE_TELEGRAM_CHANNELS` | Explicit opt-in for Telegram channel collection |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | Telethon API credentials |
| `TELEGRAM_SESSION_PATH` | Path to an already-authorized Telethon session |
| `TG_CHANNELS` | Comma-separated public channel usernames |

Copy `.env.example` to `.env` and replace placeholders locally. Never commit `.env`, real resume data, API credentials, Telegram session files, SQLite databases, or database backups.

## Source Configuration

### hh.ru

hh.ru is the default source. Public vacancy access may work without OAuth credentials, subject to API access limits. Configure `HH_CLIENT_ID` and `HH_CLIENT_SECRET` when using an OAuth application. The adapter refreshes its access token after an authentication failure.

### Habr Career

Habr Career collection is disabled. Its official API requires application activation and OAuth 2.0, limits requests to user-initiated actions, and restricts persistent storage of retrieved materials. The current pipeline stores vacancies in SQLite, so enabling this adapter would not be compliant. Re-enable it only after implementing a user-triggered, non-persistent flow against the activated application's current documentation. <https://career.habr.com/info/legal/api_rules>

### Telegram Channels

Telegram channel collection is disabled by default. Enable it only when needed:

```env
USE_TELEGRAM_CHANNELS=true
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
TELEGRAM_SESSION_PATH=.sessions/telegram
```

The harvest process uses an existing authorized Telethon session and never starts an interactive login prompt. Persist the session file securely and do not commit or share it.

## Commands

```bash
python main.py --check
python main.py --verify
python main.py --once
python main.py --once --sources hh
python main.py --once --sources all
python main.py --demo
```

- `--check` performs connectivity checks without creating or modifying the database.
- `--verify` runs the application self-verification suite.
- `--once` runs one harvest cycle.
- `--sources` selects registered source adapters.
- `--demo` sends synthetic demonstration cards using a temporary database. It does not add demo records to the production database.

Telegram commands: `/start`, `/help`, `/status`, `/rejected`, `/stats`, `/approve <id>`, and `/skip <id>`.

## Local Ollama

Set `USE_OPENROUTER=false` and configure the local model names. For a host-native installation:

```bash
ollama pull qwen3.5:9b
python main.py
```

For Docker Compose, start the optional profile:

```bash
docker compose --profile local-ollama up -d --build
docker compose exec ollama ollama pull qwen3.5:9b
```

The bot container reaches Ollama through the internal Compose service name. The Ollama host port is bound to loopback only.

## Docker

```bash
cp .env.example .env
# Edit .env and set the required credentials.
docker compose up -d --build
docker compose logs -f bot
```

The application runs as a non-root user. SQLite data and Telethon sessions are stored in the `job_hunter_data` named volume; Ollama models use `ollama_data`. Do not remove these volumes during routine updates. Back up the database and session separately before migrations or host maintenance.

## Privacy and Security

- `.env`, keys, session files, SQLite databases, WAL/SHM files, and backups are excluded from Git and Docker build contexts.
- Secret redaction covers common credential formats, authorization headers, URL credentials, and private-key blocks.
- PII redaction covers email addresses, phone-like values, and common labeled identity/address fields. It is not complete anonymization and cannot reliably identify every name or personal detail in arbitrary prose.
- Vacancy content and generated results are stored in SQLite. Protect the database, backups, logs, and host filesystem as personal data.
- Resume content is sent to the configured LLM provider after supported redaction. Review provider data-handling terms before enabling cloud inference.
- Never paste production dumps, credentials, or authenticated sessions into issues or pull requests.

## Tests and Quality Checks

Install development dependencies and run the complete local verification target:

```bash
make install-dev
make check
```

Individual CI-equivalent commands:

```bash
python -m compileall -q src tests
ruff check .
python -m pytest -q
python scripts/check_repository_hygiene.py
pip-audit -r requirements-dev.txt
if [ ! -f .env ]; then cp .env.example .env; fi
docker compose config --quiet
docker build --tag job-hunter:local .
```

CI runs lint, compilation, tests, repository-artifact checks, dependency auditing, Compose validation, and an application-image build on Python 3.10 and 3.12. A separate Gitleaks job scans repository history. The local commands above mirror those checks; Docker must be installed for the final two commands.

## Project Layout

```text
job-hunter/
├── main.py
├── configs/
│   ├── __init__.py
│   └── config.py
├── src/
│   ├── __init__.py
│   ├── main.py
│   ├── bot.py
│   └── modules/
│       ├── database.py
│       ├── hunter.py
│       ├── security.py
│       ├── verify.py
│       ├── prompts/
│       └── sources/
│           ├── __init__.py
│           ├── hh.py
│           └── telegram.py
├── scripts/
│   ├── check_repository_hygiene.py
│   └── verify.sh
├── tests/
│   ├── test_bot.py
│   ├── test_database.py
│   ├── test_hunter.py
│   ├── test_main.py
│   ├── test_repository_hygiene.py
│   ├── test_security.py
│   └── test_sources.py
├── Dockerfile
├── Dockerfile-ollama
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
└── .env.example
```

## License

MIT
