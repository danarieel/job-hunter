# Job Hunter

[EN](#english) | [RU](#русский)

## English

### Description

An adapter-based job discovery and recommendation pipeline for infrastructure, platform engineering, SRE, and operations roles. Job Hunter collects vacancies, filters obvious mismatches, evaluates relevant roles with a configurable LLM provider, stores decisions in SQLite, and delivers shortlisted vacancies to one authorized private Telegram chat.

The repository is private. The portfolio demonstration described in [docs/portfolio-demo.md](docs/portfolio-demo.md) uses synthetic data only and is intended to be recreated separately without publishing this repository or copying operational data.

### Architecture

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

### Pipeline

1. **Collect:** source adapters fetch bounded pages using timeouts, rate limiting, retries, and a circuit breaker.
2. **Normalize:** source-specific payloads become a common vacancy model. Missing optional fields are represented safely.
3. **Deduplicate:** stable source IDs are checked against active and rejected history. Inserts are protected by SQLite write transactions.
4. **Pre-filter:** deterministic stop-word checks reject obvious non-target roles before an LLM request.
5. **Stage 1:** a compact prompt asks for a strict boolean relevance decision.
6. **Stage 2:** relevant vacancies receive a score, rationale, and structured result. Resume, vacancy, and feedback context are bounded.
7. **Persist:** accepted vacancies and rejection decisions are stored separately. Invalid or unavailable LLM responses are deferred rather than treated as negative decisions.
8. **Deliver:** a database lease prevents multiple bot processes from claiming the same notification concurrently. Telegram actions update persistent vacancy state.
9. **Generate on approval:** the application letter is generated only after approval, not during bulk screening.

### Vacancy Sources

#### hh.ru

hh.ru is the default source. The adapter supports bounded pagination, configurable search terms, an optional experience filter, optional OAuth credentials, and token refresh after an authentication failure. Public API access and rate limits remain subject to hh.ru availability and policy.

Malformed items and missing optional fields are skipped or normalized. A failed page does not invalidate already collected vacancies or prevent other configured sources from being attempted.

#### Telegram channels

Telegram channel collection is optional and disabled by default. It requires Telethon API credentials and an existing authorized session. The harvest process does not start interactive login.

#### Habr Career

Habr Career collection is not enabled. The published API rules impose user-action and persistence constraints that do not fit the current automated SQLite pipeline. Do not re-enable it without a compliant, non-persistent integration.

### Filtering

Filtering combines deterministic rules with two LLM stages:

- The deterministic pre-filter removes clearly unrelated job categories without spending model tokens.
- Stage 1 performs a low-cost relevance check and must return a JSON object with a boolean `relevant` field.
- Stage 2 assigns an integer score from 1 to 10 and a short rationale. The configured `SCORE_THRESHOLD` determines whether a vacancy is accepted.
- Malformed structured output is deferred for a later cycle. It is not silently converted into a rejection.
- User feedback is redacted and bounded before being reused as evaluation context.

LLM decisions are recommendations. Review the original vacancy before applying.

### LLM Providers

Exactly one provider is selected through `USE_OPENROUTER`:

| Provider | Selection | Configuration |
|---|---|---|
| OpenRouter | `USE_OPENROUTER=true` | `OPENROUTER_API_KEY`, model names, base URL, timeout |
| Ollama | `USE_OPENROUTER=false` | Ollama URL, local model names, timeout |

OpenRouter is the default. A missing key or unavailable selected provider does not trigger an automatic switch to a different provider. Local Ollama is optional and requires no paid inference service.

Provider requests use bounded retries for transient failures. Permanent HTTP errors are not retried indefinitely. When the selected provider is unavailable, remaining vacancies are deferred for the next harvest cycle.

### Cost Control

- Deterministic filtering avoids LLM calls for obvious mismatches.
- Stage 1 uses a compact payload; Stage 2 runs only for Stage 1 candidates.
- Bulk screening asks Stage 2 not to draft a cover letter. Letter generation happens on approval.
- Resume and vacancy text are truncated to fixed context budgets; feedback is limited to recent, short entries.
- Per-cycle vacancy, page, and page-size limits bound work.
- Provider retries are limited. An unavailable provider stops further LLM work for the current cycle.
- Model selection and pricing remain operator-controlled. Review current provider pricing before enabling cloud inference.
- Exact token usage and provider spend are not persisted. Context caps and stage gating bound expected usage, but there is no per-vacancy cost ledger.

### Database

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

### Telegram

The bot accepts updates only from the configured positive private-chat ID. Message content is HTML-escaped, and vacancy links are restricted to known HTTPS source domains.

Notification state is persisted as `new`, `sending`, `sent`, `approved`, or `skipped`. Database leases coordinate concurrent processes; transient send failures release a claim for a later cycle. Telegram does not provide an idempotency key for message sends, so a process crash after Telegram accepts a message but before SQLite records success can still produce a duplicate after the lease expires. This is an unavoidable at-least-once delivery edge case.

Available actions include Approve, Skip, and Reject with feedback. Cover letters are generated on demand after approval.

### Configuration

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

### Quick Start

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

### Testing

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

### Security

- Keep the repository private. Do not change visibility or access permissions.
- Keep `.env`, SQLite files, WAL/SHM sidecars, backups, logs, Telethon sessions, and resume material out of Git and Docker build context.
- Secret and PII masking is applied to supported patterns before LLM requests and diagnostic logging. It is defense in depth, not complete anonymization.
- Resume context may be sent to the selected provider. Review its data retention and processing terms before enabling cloud inference.
- The application container runs as non-root with a read-only root filesystem, dropped Linux capabilities, and `no-new-privileges`.
- Docker volumes are persistent. Never remove them as part of routine updates.
- Gitleaks and dependency auditing are retained in CI. Do not disable or weaken these checks to make a build pass.

### Troubleshooting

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

### Limitations

- External API schemas, rate limits, and provider pricing can change.
- Vacancy deletion at the source does not automatically erase local history.
- LLM relevance scores are probabilistic and require human review.
- PII masking cannot reliably identify arbitrary names or every personal detail in free text.
- SQLite is suitable for a single-host deployment; high-volume multi-host operation would require a server database and a dedicated queue.
- Docker Compose does not currently define service healthchecks. The restart policy handles process exit, but it does not prove Telegram or LLM provider readiness.
- Telegram delivery is at-least-once around ambiguous network/process failures, not exactly-once.
- Habr Career is intentionally disabled pending a compliant integration.
- Real credential-backed end-to-end operation must be verified by the operator in the deployment environment.

### Synthetic Vacancy Example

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

### License

MIT. See [LICENSE](LICENSE).

---

## Русский

Job Hunter — модульный конвейер поиска и оценки вакансий в инфраструктуре, platform engineering, SRE и operations. Он собирает вакансии, отсекает очевидные несовпадения, оценивает кандидатов выбранной LLM, сохраняет решения в SQLite и отправляет короткий список в один разрешённый приватный Telegram-чат.

Репозиторий приватный. Демонстрация для портфолио в [docs/portfolio-demo.md](docs/portfolio-demo.md) использует только синтетические данные и должна воспроизводиться отдельно, без публикации репозитория или копирования рабочих данных.

### Архитектура и конвейер

Источники подключаются через адаптеры, данные нормализуются и дедуплицируются в SQLite. Затем детерминированный фильтр отбрасывает нерелевантные роли без затрат на LLM. Оставшиеся вакансии проходят два этапа оценки: Stage 1 определяет релевантность, Stage 2 выставляет балл и краткое обоснование. Подходящие результаты сохраняются и доставляются в Telegram с защитой от параллельного захвата уведомлений.

1. **Сбор:** адаптеры получают ограниченное число страниц с timeout, rate limit, retry и circuit breaker.
2. **Нормализация:** ответы источников приводятся к общей модели вакансии; отсутствующие необязательные поля обрабатываются безопасно.
3. **Дедупликация:** стабильные ID сверяются с активными и отклонёнными вакансиями; вставки защищены SQLite-транзакциями.
4. **Предфильтр:** stop-word правила отбрасывают очевидно неподходящие роли до LLM.
5. **Stage 1:** компактный prompt возвращает строгий boolean-ответ о релевантности.
6. **Stage 2:** релевантные вакансии получают оценку, обоснование и структурированный результат; контекст резюме, вакансии и feedback ограничен.
7. **Сохранение:** принятые вакансии и причины отклонения хранятся отдельно. Некорректный или недоступный ответ LLM откладывает обработку, а не превращается в отрицательное решение.
8. **Доставка:** lease в БД не позволяет нескольким процессам одновременно забрать одну карточку. Telegram-действия обновляют постоянный статус.
9. **Сопроводительное письмо:** генерируется только после подтверждения вакансии, а не во время массового скрининга.

### Источники вакансий

#### hh.ru

Основной источник. Адаптер поддерживает ограниченную пагинацию, настраиваемые поисковые запросы, необязательный фильтр опыта, OAuth credentials и обновление токена после ошибки аутентификации. Доступность публичного API и rate limits зависят от hh.ru.

Некорректные элементы и отсутствующие необязательные поля пропускаются или нормализуются. Ошибка одной страницы не отменяет уже собранные вакансии и не блокирует остальные источники.

#### Telegram-каналы

Необязательный источник, выключен по умолчанию. Требует Telethon API credentials и заранее авторизованную сессию. Сборщик не запускает интерактивный вход.

#### Habr Career

Сбор не включён. Опубликованные правила API содержат ограничения на действия пользователя и хранение данных, несовместимые с текущим автоматизированным SQLite-конвейером. Не включайте источник без соответствующей требованиям неперсистентной интеграции.

### Фильтрация и LLM

- Детерминированный предфильтр убирает явно неподходящие категории без расхода токенов.
- Stage 1 выполняет недорогую проверку и должен вернуть JSON-объект с boolean-полем `relevant`.
- Stage 2 присваивает целочисленный балл от 1 до 10 и короткое обоснование. Порог `SCORE_THRESHOLD` определяет принятие вакансии.
- Некорректный структурированный ответ откладывается до следующего цикла, а не превращается в отказ.
- Пользовательский feedback очищается от поддерживаемых шаблонов и ограничивается по размеру до повторного использования.

Решения LLM — рекомендации. Перед откликом проверяйте исходную вакансию.

### LLM-провайдеры

Через `USE_OPENROUTER` выбирается ровно один провайдер.

| Провайдер | Выбор | Настройки |
|---|---|---|
| OpenRouter | `USE_OPENROUTER=true` | `OPENROUTER_API_KEY`, модели, base URL, timeout |
| Ollama | `USE_OPENROUTER=false` | URL Ollama, локальные модели, timeout |

По умолчанию используется OpenRouter. Отсутствие ключа или недоступность выбранного провайдера не приводит к автоматическому переключению на другой. Локальный Ollama не требует платного inference-сервиса.

Для временных ошибок запросы повторяются ограниченное число раз. Постоянные HTTP-ошибки не повторяются бесконечно. Если провайдер недоступен, оставшиеся вакансии переносятся на следующий цикл.

### Контроль расходов

- Детерминированный фильтр не отправляет очевидно неподходящие вакансии в LLM.
- Stage 1 использует компактный payload; Stage 2 запускается только для кандидатов.
- Во время массового скрининга сопроводительное письмо не генерируется.
- Текст резюме и вакансии обрезается по фиксированному бюджету контекста; feedback ограничен короткими недавними записями.
- Лимиты на вакансии, страницы и размер страницы ограничивают объём работы за цикл.
- Повторы запросов ограничены; недоступность провайдера останавливает дальнейший LLM-inference в текущем цикле.
- Выбор моделей и тарифы контролирует оператор. Перед включением cloud inference проверяйте актуальные цены.
- Точные токены и расходы не сохраняются. Лимиты контекста ограничивают ожидаемое потребление, но отдельного учёта стоимости на вакансию нет.

### База данных

SQLite хранит активные вакансии, историю отказов, настройки и feedback. WAL, busy timeout, индексы по статусам, атомарные транзакции и дедупликация между таблицами поддерживают повторные и параллельные запуски.

Инициализация схемы применяет аддитивные миграции через SQLite `user_version`, сохраняя существующие записи. Уведомления захватываются через lease, чтобы параллельные процессы не выбирали одну карточку. При ошибке отправки claim освобождается для следующей попытки.

Резервная копия создаётся через SQLite backup API:

```python
from modules.database import Database

database = Database("job_hunter.sqlite")
database.init()
backup_path = database.backup("backups/job_hunter-2026-01-01.sqlite")
print(backup_path)
```

Храните backup вне репозитория и защищайте его так же, как исходную БД. Проверяйте восстановление на отдельной копии.

### Telegram

Бот принимает обновления только из настроенного положительного ID приватного чата. HTML-содержимое экранируется, ссылки на вакансии ограничены известными HTTPS-доменами источников.

Статусы уведомления сохраняются как `new`, `sending`, `sent`, `approved` или `skipped`. Lease координирует параллельные процессы; временная ошибка отправки освобождает claim. У Telegram нет idempotency key для отправки сообщений: если процесс упадёт после приёма сообщения Telegram, но до записи успеха в SQLite, после истечения lease возможен дубль. Это крайний случай доставки at-least-once.

Доступны действия Approve, Skip и Reject с feedback. Сопроводительное письмо создаётся по запросу после подтверждения.

### Конфигурация

Скопируйте `.env.example` в локальный, неотслеживаемый Git файл `.env`. Не помещайте реальные credentials или текст резюме в example-файл.

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Токен Bot API | Обязательно |
| `TELEGRAM_CHAT_ID` | Разрешённый ID приватного чата | Обязательно, положительное число |
| `USE_OPENROUTER` | Выбор OpenRouter или Ollama | `true` |
| `OPENROUTER_API_KEY` | Ключ OpenRouter | Для OpenRouter |
| `OPENROUTER_BASE_URL` | OpenAI-compatible API URL | `https://openrouter.ai/api/v1` |
| `OPENROUTER_MODEL_STAGE1` / `OPENROUTER_MODEL_STAGE2` | Модели этапов | `nvidia/nemotron-3.5-lightning` |
| `OPENROUTER_TIMEOUT` | Timeout OpenRouter, секунды | `300` |
| `OLLAMA_URL` | Endpoint Ollama generate | `http://localhost:11434/api/generate` |
| `MODEL_STAGE1` / `MODEL_STAGE2` | Локальные модели | `qwen3.5:9b` |
| `OLLAMA_TIMEOUT` | Timeout Ollama, секунды | `300` |
| `DB_PATH` | Путь к SQLite | `job_hunter.sqlite` |
| `HH_QUERIES` | Поисковые запросы hh.ru через запятую | См. `.env.example` |
| `HH_EXPERIENCE` | Фильтр опыта hh.ru | `between1And3` |
| `HH_PER_PAGE` / `HH_MAX_PAGES` | Ограничения пагинации | `100` / `3` |
| `HH_CLIENT_ID` / `HH_CLIENT_SECRET` | Необязательные OAuth credentials | Не заданы |
| `HH_ACCESS_TOKEN` | Готовый токен hh.ru | Не задан |
| `HH_TOKEN_EXPIRES_AT` | Время истечения токена | `0` |
| `HH_PROXY` | Необязательный proxy для hh.ru | Не задан |
| `SCORE_THRESHOLD` | Минимальный проходной балл | `7` |
| `MAX_VACANCIES_PER_CYCLE` | Лимит вакансий за цикл | `20` |
| `HARVEST_INTERVAL` | Интервал фонового цикла, секунды | `900` |
| `RESUME_TEXT` / `RESUME_URL` | Контекст резюме от оператора | Не заданы |
| `USE_TELEGRAM_CHANNELS` | Включить сбор Telegram-каналов | `false` |
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | Telethon API credentials | Не заданы |
| `TELEGRAM_SESSION_PATH` | Путь к существующей Telethon-сессии | `.sessions/telegram` |
| `TG_CHANNELS` | Публичные usernames каналов через запятую | См. `.env.example` |
| `TELEGRAM_PROXY` | Необязательный proxy Telegram Bot API | Не задан |

### Быстрый запуск

Требуется Python 3.10+, Telegram-бот и ключ OpenRouter либо локальный Ollama.

```bash
git clone git@github.com:danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Укажите `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` и credentials выбранного провайдера, затем запустите:

```bash
python main.py
```

Один цикл сбора:

```bash
python main.py --once --sources hh
```

Docker:

```bash
docker compose up -d --build
docker compose logs -f bot
```

Опциональный профиль локального Ollama: `docker compose --profile local-ollama up -d --build`; перед запуском установите `USE_OPENROUTER=false`.

### Тестирование

```bash
python -m pip install -r requirements-dev.txt
ruff check .
python -m compileall -q src tests
python -m pytest -q
python scripts/check_repository_hygiene.py
pip-audit -r requirements.txt
```

Проверка Compose и сборка образа:

```bash
cp .env.example .env
docker compose config --quiet
docker build --pull --tag job-hunter:local .
```

GitHub Actions запускает lint, compilation, tests, repository hygiene, аудит runtime-зависимостей, Compose validation, Docker build и Gitleaks history scan на Python 3.10 и 3.12.

### Безопасность

- Репозиторий должен оставаться приватным. Не меняйте его видимость и права доступа.
- Не добавляйте в Git или Docker build context файлы `.env`, SQLite и WAL/SHM sidecars, backups, logs, Telethon sessions и материалы резюме.
- Маскировка PII и секретов применяется к поддерживаемым шаблонам перед LLM-запросами и диагностическим логированием. Это defense in depth, а не полная анонимизация.
- Контекст резюме может отправляться выбранному провайдеру. Перед cloud inference изучите его условия обработки и хранения данных.
- Контейнер приложения работает без root, с read-only root filesystem, удалёнными Linux capabilities и `no-new-privileges`.
- Docker volumes постоянные. Не удаляйте их при обычном обновлении.
- Не отключайте и не ослабляйте Gitleaks и аудит зависимостей ради зелёной сборки.

### Диагностика

| Симптом | Что проверить |
|---|---|
| hh.ru возвращает 429 или 5xx | Адаптер повторяет временные ошибки и прекращает проблемную страницу после исчерпания попыток. Уменьшите объём запросов и повторите позже. |
| hh.ru возвращает некорректные данные | Невалидные элементы пропускаются; проверьте очищенные логи и актуальную структуру API. |
| OpenRouter недоступен | Проверьте ключ, доступность модели, лимиты аккаунта и сеть. Остальные вакансии откладываются; автоматического fallback на Ollama нет. |
| Ollama недоступен | Проверьте URL, наличие модели и профиль контейнера. Используйте `USE_OPENROUTER=false` только при намеренной работе с Ollama. |
| Telegram не доставляет уведомления | Проверьте токен, ID приватного чата, сеть и rate limits. Неудачный claim освобождается для следующего цикла. |
| SQLite locked | Убедитесь, что запущены только нужные экземпляры приложения; проверьте диск и дайте отработать busy timeout. |
| Connectivity diagnostics завершились успешно, но показали ошибки | `python main.py --check` носит информационный характер и всегда возвращает 0. Для exit status используйте `python main.py --verify`. |
| Telethon не находит вакансии | Проверьте opt-in, API credentials, доступность каналов и заранее авторизованный файл сессии. |

### Ограничения

- Схемы внешних API, rate limits и цены провайдеров могут меняться.
- Удаление вакансии на источнике не удаляет автоматически локальную историю.
- Оценки LLM вероятностные и требуют проверки человеком.
- PII masking не гарантирует обнаружение произвольных имён и всех личных данных в свободном тексте.
- SQLite подходит для одного хоста; высокая нагрузка и несколько хостов потребуют серверной БД и отдельной очереди.
- В Docker Compose пока нет healthchecks сервисов. Restart policy реагирует на завершение процесса, но не гарантирует готовность Telegram или LLM.
- Доставка Telegram — at-least-once при неоднозначных сетевых/процессных сбоях, а не exactly-once.
- Habr Career отключён до появления совместимой требованиям интеграции.
- Реальную работу с credentials необходимо отдельно проверить в целевом окружении.

### Синтетический пример вакансии

Пример вымышленный и не содержит данных реального работодателя, кандидата или вакансии.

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

Первый запуск добавляет `demo:platform-001`; следующие обнаруживают тот же стабильный ID и пропускают повторную оценку и запись. Stage 1 проверяет релевантность, Stage 2 выставляет балл, после чего подходящий результат сохраняется для Telegram. Сопроводительное письмо создаётся только после явного подтверждения.

### Лицензия

MIT. См. [LICENSE](LICENSE).
