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

**Job Hunter** is an adapter-based job discovery pipeline for infrastructure and software operations roles. It collects vacancies from configured sources, evaluates them with the selected LLM provider, stores results in SQLite, and delivers shortlisted vacancies to one configured private Telegram chat.

The default source is hh.ru. Telegram channel collection is optional and disabled by default. Habr Career collection is disabled because the current application persists vacancies in SQLite, which conflicts with the published Habr Career API restrictions. The application does not fabricate vacancies when a source is unavailable. The `--demo` mode uses synthetic fixtures and a temporary database.

### Stack

- Python 3.10+
- aiogram 3
- httpx and tenacity
- SQLite
- OpenRouter or local Ollama
- Optional Telethon session for Telegram channel collection
- Docker Compose

### Features

- Source adapters with rate limiting, retries, and a circuit breaker.
- hh.ru OAuth token refresh when application credentials are configured.
- Opt-in Telegram channel collection through an existing authorized Telethon session.
- Two-stage LLM evaluation with strict JSON response validation.
- Vacancy deferral when an LLM provider is unavailable.
- Atomic cross-table vacancy deduplication in SQLite.
- Telegram HTML escaping, validated source links, and authorization restricted to the configured private-chat owner.
- Supported secret and PII redaction before LLM requests and in diagnostic logs.
- SQLite data and Telegram sessions stored outside the application image.
- Non-root containers, restricted capabilities, and named Docker volumes.

### Quick Start

**Requirements:** Python 3.10+, a Telegram bot, and a private chat for notifications. Vacancy evaluation requires either an OpenRouter API key or a running local Ollama instance.

1. Create a Telegram bot with BotFather and obtain its token.
2. Get the numeric ID of the private chat that should receive notifications.
3. Clone the repository and create a virtual environment:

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

Install dependencies. Runtime dependencies are sufficient to run the application; use the development set for local checks:

```bash
python -m pip install -r requirements.txt
# For development and tests:
python -m pip install -r requirements-dev.txt
```

4. Create a local configuration file:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

5. Edit `.env`. Set these values in either provider mode:

```env
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
```

Choose **one** LLM provider:

- **OpenRouter (default):** keep `USE_OPENROUTER=true` and set `OPENROUTER_API_KEY`.
- **Local Ollama:** set `USE_OPENROUTER=false`, start Ollama, and configure local model names. See the Local Ollama section.

`TELEGRAM_CHAT_ID` must be a positive numeric ID for a private chat. The bot does not let arbitrary users claim the delivery destination through `/start`.

6. Start the application:

```bash
python main.py
```

The application starts Telegram polling, performs an initial harvest, and then continues harvesting at the configured `HARVEST_INTERVAL`.

OpenRouter is selected by default. If `USE_OPENROUTER=true` and the API key is missing, the application reports a configuration error; it does not silently switch providers. Model availability, pricing, and provider data policies can change, so review them before use. Do not send secrets or unnecessary confidential data to an LLM provider.

### Configuration

Copy `.env.example` to `.env` and change values only in the local file. Variables are grouped by purpose.

| Variable | Purpose | Default / requirement |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Telegram Bot API token | Required to run the bot |
| `TELEGRAM_CHAT_ID` | Private notification chat ID | Required; positive integer |
| `TELEGRAM_PROXY` | Proxy for the Telegram Bot API | Not set |
| `USE_OPENROUTER` | Select OpenRouter (`true`) or Ollama (`false`) | `true` |
| `OPENROUTER_API_KEY` | OpenRouter API key | Required when `USE_OPENROUTER=true` |
| `OPENROUTER_BASE_URL` | Compatible API endpoint | `https://openrouter.ai/api/v1` |
| `OPENROUTER_MODEL_STAGE1`, `OPENROUTER_MODEL_STAGE2` | OpenRouter models for the two evaluation stages | `nvidia/nemotron-3.5-lightning` |
| `OPENROUTER_TIMEOUT` | OpenRouter request timeout, seconds | `300` |
| `OLLAMA_URL` | Ollama endpoint | `http://localhost:11434/api/generate` |
| `MODEL_STAGE1`, `MODEL_STAGE2` | Local models for the two evaluation stages | `qwen3.5:9b` |
| `OLLAMA_TIMEOUT` | Ollama request timeout, seconds | `300` |
| `DB_PATH` | SQLite database path | `job_hunter.sqlite` |
| `HARVEST_INTERVAL` | Background harvest interval, seconds | `900` |
| `MAX_VACANCIES_PER_CYCLE` | Maximum vacancies processed per cycle | `20` |
| `SCORE_THRESHOLD` | Minimum accepted vacancy score | `7`, range 1–10 |
| `HH_QUERIES` | Comma-separated hh.ru search terms | Set in `.env.example` |
| `HH_EXPERIENCE` | hh.ru experience filter | `between1And3` |
| `HH_PER_PAGE`, `HH_MAX_PAGES` | hh.ru page size and page limit | `100`, `3` |
| `HH_PROXY` | Proxy for hh.ru | Not set |
| `HH_CLIENT_ID`, `HH_CLIENT_SECRET` | hh.ru OAuth application credentials | Not set; optional |
| `HH_ACCESS_TOKEN`, `HH_TOKEN_EXPIRES_AT` | Pre-issued OAuth token and expiry timestamp | Not set; expiry defaults to `0` |
| `RESUME_TEXT` | Resume text supplied as evaluation context | Not set |
| `RESUME_URL` | Public HTTPS resume page | Not set |
| `USE_TELEGRAM_CHANNELS` | Enable Telegram channel collection | `false` |
| `TELEGRAM_API_ID` | Numeric Telethon API ID | `0` (unset) |\n| `TELEGRAM_API_HASH` | Telethon API hash | Not set |
| `TELEGRAM_SESSION_PATH` | Path to an existing authorized Telethon session | `.sessions/telegram` |
| `TG_CHANNELS` | Comma-separated public channel usernames, without `@` | List in `.env.example` |

### Vacancy Sources

#### hh.ru

hh.ru is the default source. Public vacancy access may work without OAuth credentials, subject to API availability and rate limits. Configure `HH_CLIENT_ID` and `HH_CLIENT_SECRET` when using an OAuth application. The adapter supports token refresh after an authentication failure.

#### Habr Career

Habr Career collection is disabled. Its official API requires application activation and OAuth 2.0, limits requests to user-initiated actions, and restricts persistent storage of retrieved materials. The current pipeline stores vacancies in SQLite, so automated collection is not enabled. Re-enable the integration only after implementing a user-triggered, non-persistent flow that complies with the current API rules: [Habr Career API rules](https://career.habr.com/info/legal/api_rules).

#### Telegram Channels

Telegram channel collection is disabled by default. To enable it, set:

```env
USE_TELEGRAM_CHANNELS=true
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
TELEGRAM_SESSION_PATH=.sessions/telegram
```

The application uses an existing authorized Telethon session and never starts an interactive login. The session file grants access to the account: store it securely and never commit it to Git.

### Commands

```bash
python main.py --check
python main.py --verify
python main.py --once
python main.py --once --sources hh
python main.py --once --sources all
python main.py --demo
```

- `--check` runs connectivity diagnostics without creating or modifying the database. Individual check failures are logged but do not produce a non-zero exit code; treat the output as a diagnostic report, not as a CI health gate.
- `--verify` runs the built-in application verification suite and exits.
- `--once` runs one harvest cycle.
- `--sources` selects registered source adapters; accepted values are `hh`, `telegram`, and `all`.
- `--demo` sends synthetic demonstration cards through Telegram using a temporary database. Valid Telegram credentials are required; production vacancies and the production database are not modified.

Telegram commands: `/start`, `/help`, `/status`, `/rejected`, `/stats`, `/approve <id>`, and `/skip <id>`.

### Local Ollama

To run Ollama on the host, set `USE_OPENROUTER=false`, configure the model names, and pull the model:

```bash
ollama pull qwen3.5:9b
python main.py
```

For Docker Compose, use the `local-ollama` profile. Set `USE_OPENROUTER=false` in `.env` before starting it:

```bash
docker compose --profile local-ollama up -d --build
docker compose exec ollama ollama pull qwen3.5:9b
```

In Docker Compose, the bot container reaches Ollama through the internal service name `ollama`. The Ollama host port is bound to the loopback interface only.

### Docker

```bash
cp .env.example .env
# Edit .env: set Telegram credentials and choose an LLM provider.
docker compose up -d --build
docker compose logs -f bot
```

The application container runs as a non-root user. SQLite data and Telethon sessions are stored in the `job_hunter_data` named volume; Ollama models use `ollama_data`. Do not remove volumes during routine application updates. Back up and verify the database and session separately before migrations or host maintenance.

### Privacy and Security

- `.env`, keys, session files, SQLite databases and WAL/SHM sidecars, backups, and logs are excluded from Git and Docker build contexts.
- Secret redaction covers common token formats, authorization headers, URL credentials, and private-key blocks.
- PII redaction covers email addresses, phone-like values, and common labeled identity/address fields. It is not complete anonymization: arbitrary names and every personal detail in free text cannot be reliably detected.
- Vacancies and evaluation results are stored in SQLite. Protect the database, backups, logs, and host filesystem as personal data.
- Resume content may be sent to the configured LLM provider after supported redaction. Review the provider's data-handling and retention terms before enabling cloud inference.
- Never add production dumps, real resumes, credentials, or authenticated sessions to issues or pull requests.

### Tests and Quality Checks

Install development dependencies and run the complete local verification target:

```bash
python -m pip install -r requirements-dev.txt
make check
```

Individual commands:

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

`make check` runs compilation, Ruff, pytest, repository-artifact checks, and an audit of runtime dependencies from `requirements.txt`. Docker must be installed for the final two commands. CI additionally tests Python 3.10 and 3.12, builds the application image, and runs Gitleaks against Git history.

### Project Layout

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

### License

MIT. See [LICENSE](LICENSE).
