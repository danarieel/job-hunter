# Job Hunter

## Description

An adapter-based job discovery and recommendation pipeline for infrastructure, platform engineering, SRE, and operations roles. Job Hunter collects vacancies, filters obvious mismatches, evaluates relevant roles with a configurable LLM provider, stores decisions in SQLite, and delivers shortlisted vacancies to one authorized private Telegram chat.

The repository is private. The portfolio demonstration described in [docs/portfolio-demo.md](docs/portfolio-demo.md) uses synthetic data only and is intended to be recreated separately without publishing this repository or copying operational data.

## Architecture

```mermaid
flowchart TD
    A[hh.ru API] --> B[Source adapters]
    T[Optional Telegram channels] --> B
    B --> C[Normalization]
    C --> D[SQLite deduplication]
    D --> E[Deterministic pre-filter]
    E -->|obvious mismatch| R[Rejected history]
    E -->|candidate| F[LLM Stage 1 relevance]
    F -->|irrelevant| R
    F -->|relevant| G[LLM Stage 2 scoring]
    G -->|below threshold| R
    G -->|qualified| H[SQLite vacancies]
    H --> I[Leased Telegram delivery]
    I --> J[Approve / Skip / Reject]
    J --> K[Persisted status and feedback]
    J --> L[On-demand cover letter]
    M[OpenRouter or Ollama] <--> F
    M <--> G
```

The application is split into source adapters, orchestration and evaluation, persistence, Telegram interaction, and configuration. External services are accessed through HTTP clients and can be mocked in tests.

## Pipeline

1. **Collect:** source adapters fetch bounded pages using timeouts, rate limiting, retries, and a circuit breaker.
2. **Normalize:** source-specific payloads become a common vacancy model. Missing optional fields are represented safely.
3. **Deduplicate:** stable source IDs are checked against active and rejected history. Inserts are protected by SQLite write transactions.
4. **Pre-filter:** deterministic stop-word checks reject obvious non-target roles before an LLM request.
5. **Stage 1:** a compact prompt asks for a strict boolean relevance decision.
6. **Stage 2:** relevant vacancies receive a score, rationale, and structured result. Resume, vacancy, and feedback context are bounded.
7. **Persist:** accepted vacancies and rejection decisions are stored separately. Invalid or unavailable LLM responses are deferred rather than treated as negative decisions.
8. **Deliver:** a database lease prevents multiple bot processes from claiming the same notification concurrently. Telegram actions update persistent vacancy state.
9. **Generate on approval:** the application letter is generated only after approval, not during bulk screening.

## Vacancy Sources

### hh.ru

hh.ru is the default source. The adapter supports bounded pagination, configurable search terms, an optional experience filter, optional OAuth credentials, and token refresh after an authentication failure. Public API access and rate limits remain subject to hh.ru availability and policy.

Malformed items and missing optional fields are skipped or normalized. A failed page does not invalidate already collected vacancies or prevent other configured sources from being attempted.

### Telegram channels

Telegram channel collection is optional and disabled by default. It requires Telethon API credentials and an existing authorized session. The harvest process does not start interactive login.

### Habr Career

Habr Career collection is not enabled. The published API rules impose user-action and persistence constraints that do not fit the current automated SQLite pipeline. Do not re-enable it without a compliant, non-persistent integration.

## Filtering

Filtering combines deterministic rules with two LLM stages:

- The deterministic pre-filter removes clearly unrelated job categories without spending model tokens.
- Stage 1 performs a low-cost relevance check and must return a JSON object with a boolean `relevant` field.
- Stage 2 assigns an integer score from 1 to 10 and a short rationale. The configured `SCORE_THRESHOLD` determines whether a vacancy is accepted.
- Malformed structured output is deferred for a later cycle. It is not silently converted into a rejection.
- User feedback is redacted and bounded before being reused as evaluation context.

LLM decisions are recommendations. Review the original vacancy before applying.

## LLM Providers

Exactly one provider is selected through `USE_OPENROUTER`:

| Provider | Selection | Configuration |
|---|---|---|
| OpenRouter | `USE_OPENROUTER=true` | `OPENROUTER_API_KEY`, model names, base URL, timeout |
| Ollama | `USE_OPENROUTER=false` | Ollama URL, local model names, timeout |

OpenRouter is the default. A missing key or unavailable selected provider does not trigger an automatic switch to a different provider. Local Ollama is optional and requires no paid inference service.

Provider requests use bounded retries for transient failures. Permanent HTTP errors are not retried indefinitely. When the selected provider is unavailable, remaining vacancies are deferred for the next harvest cycle.

## Cost Control

- Deterministic filtering avoids LLM calls for obvious mismatches.
- Stage 1 uses a compact payload; Stage 2 runs only for Stage 1 candidates.
- Bulk screening asks Stage 2 not to draft a cover letter. Letter generation happens on approval.
- Resume and vacancy text are truncated to fixed context budgets; feedback is limited to recent, short entries.
- Per-cycle vacancy, page, and page-size limits bound work.
- Provider retries are limited. An unavailable provider stops further LLM work for the current cycle.
- Model selection and pricing remain operator-controlled. Review current provider pricing before enabling cloud inference.
- Exact token usage and provider spend are not persisted. Context caps and stage gating bound expected usage, but there is no per-vacancy cost ledger.

## Database

SQLite stores active vacancies, rejected history, settings, and feedback. WAL mode, a busy timeout, indexed status lookups, atomic write transactions, and cross-table deduplication support repeated and concurrent runs.

Schema initialization applies additive migrations using SQLite's `user_version`. Existing rows are preserved. Notification claims use a lease so concurrent bot processes do not select the same pending card. Failed sends release the claim for a later retry.

Create a consistent backup without overwriting an existing file:

```python
from modules.database import Database

database = Database("job_hunter.sqlite")
database.init()
backup_path = database.backup("backups/job_hunter-2026-01-01.sqlite")
print(backup_path)
```

Store backups outside the repository and protect them like the original database. Test restore procedures on a separate copy before relying on them.

## Telegram

The bot accepts updates only from the configured positive private-chat ID. Message content is HTML-escaped, and vacancy links are restricted to known HTTPS source domains.

Notification state is persisted as `new`, `sending`, `sent`, `approved`, or `skipped`. Database leases coordinate concurrent processes; transient send failures release a claim for a later cycle. Telegram does not provide an idempotency key for message sends, so a process crash after Telegram accepts a message but before SQLite records success can still produce a duplicate after the lease expires. This is an unavoidable at-least-once delivery edge case.

Available actions include Approve, Skip, and Reject with feedback. Cover letters are generated on demand after approval.

## Configuration

Copy `.env.example` to an untracked local `.env`. Never place real credentials or resume content in the example file.

| Variable | Purpose | Default |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot API token | Required |
| `TELEGRAM_CHAT_ID` | Authorized private chat ID | Required, positive integer |
| `USE_OPENROUTER` | Select OpenRouter or Ollama | `true` |
| `OPENROUTER_API_KEY` | OpenRouter credential | Required for OpenRouter |
| `OPENROUTER_BASE_URL` | OpenAI-compatible API base URL | `https://openrouter.ai/api/v1` |
| `OPENROUTER_MODEL_STAGE1` / `OPENROUTER_MODEL_STAGE2` | Stage models | `nvidia/nemotron-3.5-lightning` |
| `OPENROUTER_TIMEOUT` | OpenRouter timeout in seconds | `300` |
| `OLLAMA_URL` | Ollama generate endpoint | `http://localhost:11434/api/generate` |
| `MODEL_STAGE1` / `MODEL_STAGE2` | Local model names | `qwen3.5:9b` |
| `OLLAMA_TIMEOUT` | Ollama timeout in seconds | `300` |
| `DB_PATH` | SQLite path | `job_hunter.sqlite` |
| `HH_QUERIES` | Comma-separated hh.ru search terms | See `.env.example` |
| `HH_EXPERIENCE` | hh.ru experience filter | `between1And3` |
| `HH_PER_PAGE` / `HH_MAX_PAGES` | Pagination bounds | `100` / `3` |
| `HH_CLIENT_ID` / `HH_CLIENT_SECRET` | Optional hh.ru OAuth credentials | Unset |
| `HH_ACCESS_TOKEN` | Optional pre-issued hh.ru token | Unset |
| `HH_TOKEN_EXPIRES_AT` | Token expiry timestamp | `0` |
| `HH_PROXY` | Optional hh.ru proxy | Unset |
| `SCORE_THRESHOLD` | Minimum accepted score | `7` |
| `MAX_VACANCIES_PER_CYCLE` | Per-cycle processing cap | `20` |
| `HARVEST_INTERVAL` | Background interval in seconds | `900` |
| `RESUME_TEXT` / `RESUME_URL` | Operator-supplied resume context | Unset |
| `USE_TELEGRAM_CHANNELS` | Enable Telegram channel collection | `false` |
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | Telethon API credentials | Unset |
| `TELEGRAM_SESSION_PATH` | Existing Telethon session path | `.sessions/telegram` |
| `TG_CHANNELS` | Comma-separated public channel usernames | See `.env.example` |
| `TELEGRAM_PROXY` | Optional Telegram Bot API proxy | Unset |

## Quick Start

Requirements: Python 3.10+, a Telegram bot, and either an OpenRouter key or a local Ollama instance.

```bash
git clone git@github.com:danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and the selected provider credentials in `.env`, then run:

```bash
python main.py
```

For a single harvest cycle:

```bash
python main.py --once --sources hh
```

For Docker:

```bash
docker compose up -d --build
docker compose logs -f bot
```

The optional local Ollama profile is `docker compose --profile local-ollama up -d --build`; set `USE_OPENROUTER=false` first.

## Testing

Install development dependencies and run:

```bash
python -m pip install -r requirements-dev.txt
ruff check .
python -m compileall -q src tests
python -m pytest -q
python scripts/check_repository_hygiene.py
pip-audit -r requirements.txt
```

Validate container configuration and image build:

```bash
cp .env.example .env
docker compose config --quiet
docker build --pull --tag job-hunter:local .
```

GitHub Actions runs lint, compilation, tests, repository hygiene, runtime dependency auditing, Compose validation, Docker build, and Gitleaks history scanning on Python 3.10 and 3.12.

## Security

- Keep the repository private. Do not change visibility or access permissions.
- Keep `.env`, SQLite files, WAL/SHM sidecars, backups, logs, Telethon sessions, and resume material out of Git and Docker build context.
- Secret and PII masking is applied to supported patterns before LLM requests and diagnostic logging. It is defense in depth, not complete anonymization.
- Resume context may be sent to the selected provider. Review its data retention and processing terms before enabling cloud inference.
- The application container runs as non-root with a read-only root filesystem, dropped Linux capabilities, and `no-new-privileges`.
- Docker volumes are persistent. Never remove them as part of routine updates.
- Gitleaks and dependency auditing are retained in CI. Do not disable or weaken these checks to make a build pass.

## Troubleshooting

| Symptom | Action |
|---|---|
| hh.ru returns 429 or 5xx | The adapter retries transient failures and stops the affected page after exhaustion. Reduce query/page volume and retry later. |
| hh.ru returns malformed data | Invalid items are skipped; inspect sanitized logs and verify current API response shape. |
| OpenRouter is unavailable | Check the key, model availability, account limits, and network. Remaining vacancies are deferred; no automatic Ollama fallback occurs. |
| Ollama is unavailable | Check the service URL, model pull status, and container profile. Set `USE_OPENROUTER=false` only when intentionally using Ollama. |
| Telegram delivery fails | Check bot token, private chat ID, network, and Telegram rate limits. Failed claims are released for a later cycle. |
| SQLite is locked | Confirm only intended application instances are running, check disk health, and allow the configured busy timeout to work. |
| Connectivity diagnostics report failures but exit successfully | `python main.py --check` is informational and always exits with status 0. Inspect its logs; use `python main.py --verify` for the verification suite's exit status. |
| Telethon source is empty | Confirm explicit opt-in, API credentials, channel visibility, and an already-authorized session file. |

## Limitations

- External API schemas, rate limits, and provider pricing can change.
- Vacancy deletion at the source does not automatically erase local history.
- LLM relevance scores are probabilistic and require human review.
- PII masking cannot reliably identify arbitrary names or every personal detail in free text.
- SQLite is suitable for a single-host deployment; high-volume multi-host operation would require a server database and a dedicated queue.
- Docker Compose does not currently define service healthchecks. The restart policy handles process exit, but it does not prove Telegram or LLM provider readiness.
- Telegram delivery is at-least-once around ambiguous network/process failures, not exactly-once.
- Habr Career is intentionally disabled pending a compliant integration.
- Real credential-backed end-to-end operation must be verified by the operator in the deployment environment.

## Synthetic Vacancy Example

The following example is fabricated and contains no real employer, candidate, or vacancy data.

```json
{
  "id": "demo:platform-001",
  "source": "demo",
  "title": "Platform Engineer",
  "employer": "Example Systems",
  "description": "Maintain Linux services, build CI pipelines, and improve Kubernetes observability.",
  "location": "Remote",
  "score": 8,
  "verdict": "Strong match for Linux, automation, and platform operations."
}
```

A first run inserts `demo:platform-001`; subsequent runs detect the same stable ID and skip duplicate evaluation and persistence. Stage 1 checks relevance, Stage 2 scores the vacancy, and a qualified result is stored for Telegram delivery. The cover letter is generated only after an explicit approval.

## License

MIT. See [LICENSE](LICENSE).
