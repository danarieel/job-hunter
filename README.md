# Job Hunter

[English](#english) | [Русский](#русский)

---

## Русский

### Описание

**Job Hunter** — конвейер поиска вакансий для инфраструктурных и software operations-специалистов. Приложение собирает вакансии из подключённых источников, оценивает их с помощью выбранного LLM-провайдера, сохраняет результаты в SQLite и отправляет подходящие предложения в один настроенный приватный чат Telegram.

Основной источник — hh.ru. Сбор из Telegram-каналов доступен как отдельная опция и выключен по умолчанию. Интеграция с Habr Career отключена: текущая архитектура сохраняет вакансии в SQLite, что несовместимо с ограничениями опубликованных правил API Habr Career. Если источник недоступен, приложение не подменяет реальные вакансии вымышленными. Режим `--demo` использует синтетические данные и временную базу.

### Стек

- Python 3.10+
- aiogram 3
- httpx и tenacity
- SQLite
- OpenRouter или локальный Ollama
- Telethon для необязательного сбора из Telegram-каналов
- Docker Compose

### Возможности

- Адаптеры источников с ограничением частоты запросов, повторами и circuit breaker.
- Обновление OAuth-токена hh.ru при наличии учётных данных OAuth-приложения.
- Необязательный сбор из Telegram-каналов через уже авторизованную сессию Telethon.
- Двухэтапная оценка вакансий через LLM со строгой проверкой JSON-ответов.
- Отложенная обработка вакансий при недоступности LLM-провайдера.
- Атомарная дедупликация вакансий между таблицами SQLite.
- Экранирование HTML для Telegram, проверка ссылок на источники и авторизация только настроенного владельца приватного чата.
- Маскирование поддерживаемых форматов секретов и PII перед запросами к LLM и при записи диагностических логов.
- Хранение SQLite и сессий Telegram вне образа приложения.
- Контейнеры без root, ограниченные права и именованные Docker volumes.

### Быстрый старт

**Требования:** Python 3.10+, Telegram-бот и приватный чат для уведомлений. Для оценки вакансий нужен либо ключ OpenRouter, либо запущенный локальный Ollama.

1. Создайте Telegram-бота через BotFather и получите токен.
2. Узнайте числовой ID приватного чата, в который бот должен отправлять уведомления.
3. Клонируйте репозиторий и подготовьте окружение:

```bash
git clone https://github.com/danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
```

Linux / macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Установите зависимости. Для обычного запуска достаточно runtime-зависимостей; для локальных проверок используйте dev-набор:

```bash
python -m pip install -r requirements.txt
# Для разработки и тестов:
python -m pip install -r requirements-dev.txt
```

4. Создайте локальный файл конфигурации:

```bash
cp .env.example .env
```

В Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

5. Отредактируйте `.env`. В любом режиме задайте:

```env
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
```

Выберите **один** LLM-провайдер:

- **OpenRouter (по умолчанию):** оставьте `USE_OPENROUTER=true` и задайте `OPENROUTER_API_KEY`.
- **Локальный Ollama:** установите `USE_OPENROUTER=false`, запустите Ollama и настройте локальные модели. Инструкции приведены в разделе «Локальный Ollama».

`TELEGRAM_CHAT_ID` должен быть положительным числовым ID приватного чата. Команда `/start` не позволяет произвольному пользователю назначить себя получателем уведомлений.

6. Запустите приложение:

```bash
python main.py
```

Приложение запускает Telegram polling, выполняет первоначальный сбор и затем продолжает сбор с интервалом `HARVEST_INTERVAL`.

OpenRouter выбран по умолчанию. Если `USE_OPENROUTER=true`, но ключ отсутствует, приложение сообщает об ошибке конфигурации и не переключается на другой провайдер автоматически. Стоимость, доступность моделей и правила обработки данных провайдера могут меняться: проверьте их перед использованием. Не отправляйте провайдеру секреты и конфиденциальные данные без необходимости и проверки его условий.

### Конфигурация

Скопируйте `.env.example` в `.env` и меняйте значения только в локальном файле. Переменные сгруппированы по назначению.

| Переменная | Назначение | Значение по умолчанию / условие |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Токен Telegram Bot API | Обязательно для запуска бота |
| `TELEGRAM_CHAT_ID` | ID приватного чата-получателя | Обязательно; положительное число |
| `TELEGRAM_PROXY` | Прокси для Telegram Bot API | Не задан |
| `USE_OPENROUTER` | Выбор OpenRouter (`true`) или Ollama (`false`) | `true` |
| `OPENROUTER_API_KEY` | Ключ OpenRouter | Обязателен при `USE_OPENROUTER=true` |
| `OPENROUTER_BASE_URL` | Совместимый API endpoint | `https://openrouter.ai/api/v1` |
| `OPENROUTER_MODEL_STAGE1`, `OPENROUTER_MODEL_STAGE2` | Модели двух этапов оценки в OpenRouter | `nvidia/nemotron-3.5-lightning` |
| `OPENROUTER_TIMEOUT` | Таймаут запросов OpenRouter, секунды | `300` |
| `OLLAMA_URL` | Endpoint Ollama | `http://localhost:11434/api/generate` |
| `MODEL_STAGE1`, `MODEL_STAGE2` | Локальные модели двух этапов | `qwen3.5:9b` |
| `OLLAMA_TIMEOUT` | Таймаут запросов Ollama, секунды | `300` |
| `DB_PATH` | Путь к SQLite | `job_hunter.sqlite` |
| `HARVEST_INTERVAL` | Интервал фонового сбора, секунды | `900` |
| `MAX_VACANCIES_PER_CYCLE` | Максимум вакансий за цикл | `20` |
| `SCORE_THRESHOLD` | Минимальная оценка вакансии | `7`, диапазон 1–10 |
| `HH_QUERIES` | Поисковые запросы hh.ru через запятую | Набор запросов из `.env.example` |
| `HH_EXPERIENCE` | Фильтр опыта hh.ru | `between1And3` |
| `HH_PER_PAGE`, `HH_MAX_PAGES` | Размер страницы и лимит страниц hh.ru | `100`, `3` |
| `HH_PROXY` | Прокси для hh.ru | Не задан |
| `HH_CLIENT_ID`, `HH_CLIENT_SECRET` | OAuth-реквизиты приложения hh.ru | Не заданы; опциональны |
| `HH_ACCESS_TOKEN`, `HH_TOKEN_EXPIRES_AT` | Предварительно выданный OAuth-токен и срок его действия | Не заданы; срок по умолчанию `0` |
| `RESUME_TEXT` | Текст резюме для контекста оценки | Не задан |
| `RESUME_URL` | Публичная HTTPS-страница резюме | Не задан |
| `USE_TELEGRAM_CHANNELS` | Включение сбора из Telegram-каналов | `false` |
| `TELEGRAM_API_ID` | Числовой API ID Telethon | `0` (не задан) |\n| `TELEGRAM_API_HASH` | API hash Telethon | Не задан |
| `TELEGRAM_SESSION_PATH` | Путь к уже авторизованной сессии Telethon | `.sessions/telegram` |
| `TG_CHANNELS` | Username публичных каналов через запятую, без `@` | Список из `.env.example` |

### Источники вакансий

#### hh.ru

hh.ru — источник по умолчанию. Доступ к публичным вакансиям может работать без OAuth, с учётом доступности API и ограничений частоты запросов. При использовании OAuth-приложения задайте `HH_CLIENT_ID` и `HH_CLIENT_SECRET`. Адаптер поддерживает обновление токена после ошибки аутентификации.

#### Habr Career

Сбор из Habr Career отключён. Официальный API требует активации приложения и OAuth 2.0, ограничивает запросы действиями пользователя и накладывает ограничения на постоянное хранение полученных материалов. Текущий pipeline сохраняет вакансии в SQLite, поэтому автоматический сбор не включён. Возвращать интеграцию можно только после реализации пользовательского, неперсистентного сценария в соответствии с актуальными правилами API: [правила API Habr Career](https://career.habr.com/info/legal/api_rules).

#### Telegram-каналы

Сбор из Telegram-каналов выключен по умолчанию. Для включения задайте:

```env
USE_TELEGRAM_CHANNELS=true
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
TELEGRAM_SESSION_PATH=.sessions/telegram
```

Приложение использует уже авторизованную сессию Telethon и не запускает интерактивный вход. Файл сессии даёт доступ к аккаунту: храните его в защищённом месте и не добавляйте в Git.

### Команды

```bash
python main.py --check
python main.py --verify
python main.py --once
python main.py --once --sources hh
python main.py --once --sources all
python main.py --demo
```

- `--check` выполняет диагностические проверки подключений без создания или изменения базы данных. Ошибки отдельных проверок выводятся в лог, но сами по себе не приводят к ненулевому exit code; используйте вывод команды для ручной диагностики, а не как CI health gate.
- `--verify` запускает встроенный набор проверок приложения и завершает работу.
- `--once` выполняет один цикл сбора.
- `--sources` выбирает зарегистрированные адаптеры источников; допустимые значения: `hh`, `telegram`, `all`.
- `--demo` отправляет синтетические демонстрационные карточки через Telegram, используя временную базу данных. Для режима нужны рабочие Telegram-реквизиты; реальные вакансии и production-база не изменяются.

Команды Telegram: `/start`, `/help`, `/status`, `/rejected`, `/stats`, `/approve <id>` и `/skip <id>`.

### Локальный Ollama

Для запуска Ollama на хосте установите `USE_OPENROUTER=false`, настройте имена моделей и загрузите модель:

```bash
ollama pull qwen3.5:9b
python main.py
```

Для Docker Compose используйте профиль `local-ollama`. Перед запуском установите `USE_OPENROUTER=false` в `.env`:

```bash
docker compose --profile local-ollama up -d --build
docker compose exec ollama ollama pull qwen3.5:9b
```

В Docker Compose контейнер бота обращается к Ollama через внутреннее имя сервиса `ollama`. Порт Ollama на хосте привязан только к loopback-интерфейсу.

### Docker

```bash
cp .env.example .env
# Отредактируйте .env: задайте Telegram-реквизиты и выберите LLM-провайдера.
docker compose up -d --build
docker compose logs -f bot
```

Контейнер приложения работает не от root. SQLite и сессии Telethon хранятся в именованном volume `job_hunter_data`; модели Ollama — в `ollama_data`. Не удаляйте volumes при обычном обновлении приложения. Перед миграциями и обслуживанием хоста отдельно создавайте и проверяйте резервные копии базы и сессии.

### Приватность и безопасность

- `.env`, ключи, файлы сессий, SQLite-базы и их WAL/SHM-файлы, резервные копии и логи исключены из Git и Docker build context.
- Маскирование секретов охватывает распространённые форматы токенов, заголовки авторизации, учётные данные в URL и блоки приватных ключей.
- Маскирование PII охватывает email, телефоноподобные значения и распространённые подписанные поля идентификаторов и адресов. Это не полная анонимизация: произвольные имена и все персональные сведения в свободном тексте надёжно определить невозможно.
- Вакансии и результаты оценки сохраняются в SQLite. Защищайте базу, резервные копии, логи и файловую систему хоста как данные, содержащие персональную информацию.
- Текст резюме может отправляться выбранному LLM-провайдеру после поддерживаемого маскирования. Проверьте правила обработки и хранения данных провайдера до включения облачной модели.
- Не добавляйте production-дампы, реальные резюме, учётные данные и авторизованные сессии в issues или pull requests.

### Тесты и проверки качества

Установите dev-зависимости и выполните полный локальный набор проверок:

```bash
python -m pip install -r requirements-dev.txt
make check
```

Отдельные команды:

```bash
python -m compileall -q src tests
ruff check .
python -m pytest -q
python scripts/check_repository_hygiene.py
pip-audit -r requirements.txt
cp .env.example .env
docker compose config --quiet
docker build --tag job-hunter:local .
```

`make check` выполняет компиляцию, Ruff, pytest, проверку артефактов репозитория и аудит runtime-зависимостей из `requirements.txt`. Для двух последних Docker-команд нужен установленный Docker. CI дополнительно проверяет Python 3.10 и 3.12, собирает образ приложения и запускает Gitleaks по истории Git.

### Структура проекта

```text
job-hunter/
├── .github/workflows/ci.yml
├── configs/
│   └── config.py
├── docs/
│   └── deep-cleanup-audit-plan.md
├── scripts/
│   ├── check_repository_hygiene.py
│   └── verify.sh
├── src/
│   ├── bot.py
│   ├── main.py
│   └── modules/
│       ├── database.py
│       ├── hunter.py
│       ├── security.py
│       ├── verify.py
│       ├── prompts/
│       └── sources/
├── tests/
├── .env.example
├── Dockerfile
├── Dockerfile-ollama
├── docker-compose.yml
├── Makefile
├── pyproject.toml
├── requirements.txt
└── requirements-dev.txt
```

### Лицензия

MIT. См. [LICENSE](LICENSE).

---

## English

### Description

Job Hunter is a private, adapter-based job discovery pipeline for infrastructure and software operations roles. It collects vacancies, normalizes source data, removes duplicates, evaluates relevance with a configurable LLM provider, stores results in SQLite, and delivers shortlisted vacancies to one configured private Telegram chat.

The default source is hh.ru. Telegram channel collection is opt-in. Habr Career automation is disabled because its published API terms do not fit the application's recurring collection and persistent-storage model. The application does not fabricate vacancies when a source is unavailable.

### Architecture

The application keeps source adapters, pipeline orchestration, evaluation, persistence, and Telegram delivery separate.

```mermaid
flowchart TD
    HH[hh.ru API] --> Adapters[Source adapters]
    TG[Optional Telegram channels] --> Adapters
    Adapters --> Normalize[Normalize vacancy]
    Normalize --> Dedup[SQLite deduplication]
    Dedup --> Keyword[Cheap keyword filter]
    Keyword --> Stage1[LLM stage 1: relevance]
    Stage1 -->|Irrelevant| Rejected[Rejected records]
    Stage1 -->|Relevant| Stage2[LLM stage 2: score and verdict]
    Stage2 --> Threshold{Score threshold}
    Threshold -->|Below threshold| Rejected
    Threshold -->|Accepted| Store[SQLite vacancies]
    Store --> Delivery[Leased Telegram delivery]
    Delivery --> Owner[Private owner chat]
    Owner -->|Approve| Letter[Generate cover letter on demand]
    Letter --> Store
    Owner -->|Skip or reject| Store
```

Key modules:

- `src/modules/sources/`: source registry, rate limiting, retries, circuit breaker, and source adapters.
- `src/modules/hunter.py`: normalization handoff, filtering, two-stage LLM evaluation, and harvest orchestration.
- `src/modules/database.py`: SQLite schema, non-destructive migrations, deduplication, notification leases, and backup.
- `src/modules/security.py`: credential and supported PII redaction.
- `src/bot.py`: private-chat authorization, Telegram formatting, callbacks, and delivery.
- `configs/config.py`: environment-backed configuration.

### Pipeline

1. **Collect.** The selected source adapter requests a bounded set of vacancies.
2. **Normalize.** Source-specific records are converted into a common vacancy model. Missing optional fields receive safe defaults; malformed items are skipped.
3. **Deduplicate.** IDs are checked against active and rejected records and against the current harvest cycle before any LLM call.
4. **Filter.** Obvious mismatches are rejected by a low-cost keyword filter.
5. **Evaluate.** Stage 1 asks the configured model for a strict boolean relevance result. Stage 2 scores relevant vacancies and produces a short verdict.
6. **Persist.** Accepted vacancies and rejection metadata are stored in SQLite. Provider failures defer the affected vacancy instead of marking it irrelevant.
7. **Deliver.** Pending cards are claimed with a time-limited, per-worker lease and sent to the configured private Telegram chat.
8. **Approve.** A cover letter is generated only after explicit approval, avoiding unnecessary generation for every collected vacancy.

### Vacancy Sources

- **hh.ru:** default REST API source. Supports bounded pagination, request timeouts, rate limiting, retry handling, defensive parsing, and optional OAuth token refresh.
- **Telegram channels:** optional Telethon source. Disabled by default; requires API credentials and an existing authorized session. The application does not start interactive login.
- **Habr Career:** disabled. Its current published API rules are incompatible with this application's automated persistent-storage workflow.

A temporary source failure is logged and isolated to that source/query. Existing database records are not deleted when a source is unavailable. The application does not currently reconcile stored vacancies against deleted or archived hh.ru postings.

### Filtering

The first filter rejects obvious non-target roles using a small keyword list. Remaining vacancies go through stage 1, which must return a JSON object with a boolean `relevant` field.

Only relevant vacancies reach stage 2. Stage 2 must return:

- `score`: integer from 1 to 10;
- `verdict`: short text explaining the match;
- `cover_letter`: empty during normal harvesting; generated after approval.

A vacancy is persisted as accepted only when its score meets `SCORE_THRESHOLD`. Invalid or incomplete model output is treated as a processing failure, not as a negative relevance decision.

### LLM Providers

Exactly one provider is selected through `USE_OPENROUTER`:

- **OpenRouter:** default provider. Requires `OPENROUTER_API_KEY`; model names are configurable separately for both stages.
- **Ollama:** local provider. Set `USE_OPENROUTER=false` and configure the local endpoint and model names.

Provider selection is explicit. Missing OpenRouter credentials or an unavailable provider do not silently trigger a fallback to another provider. Requests have configured timeouts and bounded retries. Responses are parsed and validated before their values enter the database.

### Cost Control

- Keyword filtering runs before the first LLM request.
- Stage 2 runs only for vacancies accepted by stage 1.
- Cover letters are generated only after the owner approves a vacancy.
- Duplicate IDs are skipped before evaluation, including duplicates returned in the same cycle after a previous evaluation failure.
- `MAX_VACANCIES_PER_CYCLE`, `HH_PER_PAGE`, and `HH_MAX_PAGES` bound collection volume.
- `--demo` uses synthetic fixtures and a temporary database.

Cloud inference may incur charges. Review current model pricing, provider retention policies, and data-processing terms before sending resume content.

### Database

SQLite stores accepted vacancies, rejected vacancies, settings, and redacted user feedback. The database uses WAL mode, a busy timeout, restrictive file permissions on POSIX systems, indexed status/date fields, and atomic cross-table deduplication.

Schema changes use `PRAGMA user_version` migrations. Migrations are additive and do not reset existing records. Telegram notification claims use unique lease tokens so concurrent bot workers do not claim the same pending card. Expired leases can be retried after a worker stops unexpectedly.

Create a consistent SQLite backup with the database API's `backup_to(destination)` method. The destination must not already exist. Verify the backup before relying on it, and keep backups outside Git and the application image. The backup method uses SQLite's online backup API and runs `PRAGMA integrity_check`.

### Telegram

The bot accepts updates only from the configured positive private-chat ID. User-controlled text is HTML-escaped, and vacancy links are restricted to known HTTPS source domains.

Delivery failures release the current worker's lease so the vacancy can be retried. A successful send is marked as sent only by the worker that owns the lease. Delivery is **at-least-once**, not exactly-once: if Telegram accepts a message and the process crashes before SQLite records success, the expired lease can lead to a later duplicate. Telegram does not provide an idempotency key for this send operation.

Approve and Skip callbacks update the stored vacancy status. Cover-letter generation runs only after approval. Rejection comments are redacted before persistence and may be used as evaluation feedback.

### Configuration

Copy `.env.example` to an untracked local `.env`. Never commit real values.

| Variable | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Bot credentials and the authorized private destination |
| `USE_OPENROUTER` | Select OpenRouter (`true`) or Ollama (`false`) |
| `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL` | OpenRouter access |
| `OPENROUTER_MODEL_STAGE1`, `OPENROUTER_MODEL_STAGE2` | OpenRouter models |
| `OLLAMA_URL`, `MODEL_STAGE1`, `MODEL_STAGE2` | Local Ollama endpoint and models |
| `OPENROUTER_TIMEOUT`, `OLLAMA_TIMEOUT` | Provider request timeouts in seconds |
| `DB_PATH` | SQLite database path |
| `HH_QUERIES`, `HH_EXPERIENCE` | hh.ru search terms and experience filter |
| `HH_PER_PAGE`, `HH_MAX_PAGES` | hh.ru pagination bounds |
| `HH_CLIENT_ID`, `HH_CLIENT_SECRET`, `HH_ACCESS_TOKEN` | Optional hh.ru OAuth credentials |
| `MAX_VACANCIES_PER_CYCLE`, `HARVEST_INTERVAL` | Harvest volume and schedule |
| `SCORE_THRESHOLD` | Minimum accepted score, from 1 to 10 |
| `RESUME_TEXT`, `RESUME_URL` | Optional candidate context; treat as sensitive data |
| `USE_TELEGRAM_CHANNELS`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | Optional Telegram channel collection |
| `TELEGRAM_SESSION_PATH`, `TG_CHANNELS` | Existing Telethon session path and channel list |

See `.env.example` for the complete variable list and defaults.

### Quick Start

Requirements: Python 3.10+, a Telegram bot, and a private Telegram chat. Evaluation requires either an OpenRouter key or a local Ollama instance.

```bash
git clone https://github.com/danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows PowerShell, activate with `.venv\\Scripts\\Activate.ps1` and copy the template with `Copy-Item .env.example .env`.

Set `TELEGRAM_BOT_TOKEN` and a positive private `TELEGRAM_CHAT_ID`. Then configure exactly one LLM provider and start the application:

```bash
python main.py
```

Docker Compose is also supported:

```bash
cp .env.example .env
# Edit .env before starting the service.
docker compose up -d --build
docker compose logs -f bot
```

SQLite data and Telethon sessions are stored in the `job_hunter_data` named volume. Ollama models use `ollama_data`. Do not remove these volumes during routine updates.

### Synthetic Vacancy Example

The following example is fictional and contains no personal data:

```json
{
  "id": "hh:synthetic-2048",
  "source": "hh",
  "title": "Platform Engineer",
  "employer": "Example Cloud Systems",
  "description": "Operate Linux services, maintain Docker workloads, improve CI pipelines, and support Kubernetes deployments.",
  "location": "Remote",
  "remote": true
}
```

Example anonymized pipeline result:

```json
{
  "id": "hh:synthetic-2048",
  "stage1": {"relevant": true},
  "stage2": {
    "score": 8,
    "verdict": "Strong infrastructure match; Kubernetes production depth should be verified.",
    "cover_letter": ""
  },
  "persistence": "accepted",
  "telegram_delivery": "sent"
}
```

The cover letter remains empty until the owner approves the card. The actual demo command uses synthetic fixtures and a temporary database; it does not modify production vacancy history.

### Testing

Install development dependencies and run the local checks:

```bash
python -m pip install -r requirements-dev.txt
make check
```

CI validates Python 3.10 and 3.12, Ruff, compilation, pytest, repository artifact paths, runtime dependency vulnerabilities, Docker Compose configuration, application image build, and Gitleaks history scanning.

Tests use synthetic fixtures and mocked external APIs. They do not prove that the operator's real hh.ru, LLM, or Telegram credentials work. Run a credential-backed smoke test in the deployment environment before production use.

### Security

- Keep the repository private. Do not copy real vacancy history, resumes, tokens, contact details, SQLite files, backups, or Telethon sessions into public repositories or demo artifacts.
- `.env`, private keys, sessions, databases, WAL/SHM sidecars, logs, and backups are excluded from Git and Docker build context.
- Gitleaks scans repository history; the hygiene script checks tracked and reachable Git paths for private runtime artifacts.
- Supported secret and PII patterns are redacted from prompts and logs. Redaction is defense in depth, not complete anonymization.
- Resume content may be sent to the selected LLM provider. Review provider data handling and retention before enabling cloud inference.
- The application container runs as non-root, uses a read-only root filesystem, drops Linux capabilities, and stores mutable application data in a named volume.
- No Git history rewrite is performed automatically. Historical PII found in older committed template versions requires a separately approved history-cleanup plan.

### Troubleshooting

- **No Telegram cards:** verify the bot token, positive private chat ID, and that the bot can message that chat.
- **Telegram conflict:** ensure only one polling instance is running.
- **hh.ru timeout or HTTP error:** check network access, proxy settings, API availability, and request limits. The failed source cycle is logged; existing records remain intact.
- **Repeated hh.ru 401:** verify OAuth client credentials or remove an expired static token.
- **OpenRouter authentication failure:** verify `OPENROUTER_API_KEY`; provider selection does not fall back automatically.
- **Ollama unavailable:** verify `USE_OPENROUTER=false`, the endpoint, the running service, and that the configured models are installed.
- **Vacancy deferred:** inspect sanitized logs for a provider timeout or invalid structured response. The vacancy is not automatically rejected for an infrastructure failure.
- **Database locked:** ensure the database is on a local filesystem with SQLite locking support and avoid multiple unrelated writers.
- **Run diagnostics:** `python main.py --check` reports connectivity diagnostics; it is not a CI health gate and does not guarantee a successful end-to-end harvest.

### Limitations

- hh.ru results reflect the API response at collection time. Stored vacancies are not currently reconciled against later deletion or archival.
- Habr Career automated collection is disabled.
- Telegram delivery is at-least-once; a crash between a successful Telegram send and the SQLite status update can cause a later duplicate.
- PII redaction cannot reliably identify arbitrary names or every personal detail in free text.
- LLM scores are heuristic and require human review. They are not a hiring decision.
- Live end-to-end checks require the operator's own credentials and deployment environment.
- Backup restore, Ollama model availability, and volume recovery must be verified on the target host.

### Portfolio Demo

A safe, synthetic-only portfolio demonstration plan is maintained in [docs/portfolio-demo.md](docs/portfolio-demo.md). It is a concept document, not a publication of this private repository.

### License

MIT. See [LICENSE](LICENSE).
