# Job Hunter — AI Career Agent

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![aiogram](https://img.shields.io/badge/aiogram-3.x-2AABEE)](https://docs.aiogram.dev/)
[![OpenRouter](https://img.shields.io/badge/OpenRouter-free-blue)](https://openrouter.ai/)
[![License](https://img.shields.io/badge/License-MIT-green)](https://github.com/danarieel)

**🌐 Languages / Языки:** [English](#english) · [Русский](#russian)

---

<a id="english"></a>
## 🇬🇧 English

An automated job‑hunting pipeline for IT/infrastructure roles. It fetches vacancies from hh.ru and other sources (Habr, Telegram channels), filters them with a two‑stage LLM pipeline (**OpenRouter / `nvidia/nemotron-3.5-lightning:free`** — free cloud model, no local Ollama needed), and sends finalist cards to Telegram. The cover letter is generated **only after you tap “✅ Approve”** (deep evaluation in the vacancy's own language, with full context and trap-phrase handling), so the LLM is not spent on uninteresting vacancies. If the HH API is unavailable, the cycle is skipped rather than polluting your real queue with fabricated vacancies. Synthetic cards are available only in explicit demo mode.

> **No hh.ru token?** Real vacancy collection requires working HH API access. When the source is unavailable, the cycle logs the failure and continues without creating fake vacancy records. Use `python main.py --demo` only to test Telegram delivery.

### How it works

1. **Collection** — `modules/sources/` contains pluggable adapters. HH.ru uses its API and requires valid access; Habr Career is an explicit one-shot integration only: it requires an activated OAuth application, `HABR_ACCESS_TOKEN`, and the API base URL from the [official documentation](https://career.habr.com/info/api); Telegram collection is opt-in and requires Telethon credentials. An unavailable source is skipped, never replaced with fake jobs.
2. **Deduplication** — `database.py` stores vacancy IDs in SQLite, so no duplicate ever reaches you.
3. **Two‑stage filtering** —
   * **Stage 1 (fast)** — `nvidia/nemotron-3.5-lightning:free` (OpenRouter) checks the vacancy against a hard stop‑word list and a relevance prompt → `{"relevant": true/false}`.
   * **Stage 2 (deep)** — `nvidia/nemotron-3.5-lightning:free` (OpenRouter) compares the vacancy against your full resume (`RESUME_TEXT` / `RESUME_URL`), assigns a score **1–10**, and writes a pros/cons verdict. The grounded cover letter (in the vacancy's own language, with full context and trap-phrase handling) is generated separately — after you tap **✅ Approve**
4. **Telegram delivery** — `bot.py` (aiogram 3) posts a card with title, company, score, verdict and inline buttons; after **✅ Approve** it sends the generated cover letter to your chat.

### Pluggable sources (multi-source)

The pipeline is not hard‑wired to one source. The framework lives in `modules/sources/`:

- `BaseSource` — abstract source with `fetch_vacancies(query, page, per_page, **extra)`, integrated with `RateLimiter` (token bucket), retries (tenacity) and a `CircuitBreaker` (auto‑recovery).
- Sources are registered with the `@register_source` decorator and resolved via `_SOURCE_REGISTRY` / `get_source(key)` / `list_sources()`.
- `harvest_all_sources(db, sources)` iterates over selected sources and runs the full stage1 → stage2 → Telegram flow per source, with dedup and persistence.

Run harvest on specific source(s) only:

```bash
python main.py --once --sources hh
python main.py --once --sources habr
python main.py --once --sources all
```

### Quick start

```bash
git clone https://github.com/danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # fill in your Telegram token and chat ID
python main.py
```

The bot uses **OpenRouter** by default (no local Ollama needed). Set your free API key in `.env`:

```bash
export OPENROUTER_API_KEY=...   # get free key at https://openrouter.ai
```

To use a **local Ollama** instead, set `USE_OPENROUTER=false` and pull the model:

```bash
ollama pull qwen3.5:9b
```

### Demo / testing without an hh.ru token

No `HH_ACCESS_TOKEN`? Real HH collection may be unavailable, depending on your API access. Normal harvesting will not invent vacancies. The explicit demo command below inserts clearly labelled synthetic cards for delivery testing:

```bash
python main.py --demo      # insert + send synthetic cards right away
python main.py --check     # connectivity / model diagnostics
python main.py --once      # single real-source harvest cycle
```

### Commands

| Command | Description |
|---------|-------------|
| `/start` | Greeting + save this chat for delivery |
| `/help` | Full command reference |
| `/status` | List current `new` / `sent` vacancies |
| `/rejected` | Recently rejected vacancies with reasons |
| `/stats` | Database stats (new/sent/approved/skipped/rejected) |
| `/approve <id>` | Mark as approved + generate personalised cover letter |
| `/skip <id>` | Mark as skipped |

### Project layout

```
job-hunter/
├── main.py                 # entry point + background harvest loop
├── config.py               # all settings (env, prompt paths)
├── bot.py                  # aiogram 3 bot
├── pyproject.toml          # packaging + ruff config
├── Makefile                # install / test / lint / check
├── requirements.txt
├── .env.example
├── Dockerfile-ollama       # pinned, non-root Ollama image
├── docker-compose.yml      # bot + optional local Ollama profile
├── .github/workflows/ci.yml
├── modules/
│   ├── database.py         # SQLite: dedup + statuses
│   ├── hunter.py           # source-agnostic harvest + OpenRouter filtering
│   ├── sources/
│   │   ├── __init__.py     # BaseSource, RateLimiter, CircuitBreaker, registry
│   │   ├── hh.py           # hh.ru source adapter
│   │   └── habr.py         # habr.com source adapter
│   │   └── prompts/
│   │       ├── stage1_9b.md
│   │       └── stage2_9b.md
│   └── verify.py            # self-verification suite
└── tests/
    ├── test_database.py
    ├── test_hunter.py
    └── test_sources.py
```

### Docker

```bash
cp .env.example .env
# Set TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID and OPENROUTER_API_KEY.
docker compose up -d --build
docker compose logs -f bot
```

For local Ollama, set `USE_OPENROUTER=false` in `.env` and start the optional service:

```bash
docker compose --profile local-ollama up -d --build
docker compose exec ollama ollama pull qwen3.5:9b
```

The bot runs as a non-root user. SQLite data and the Telethon session are stored in the persistent `job_hunter_data` volume. The Ollama model cache uses the separate `ollama_data` volume.

### Лицензия

MIT © danarieel

---

<a id="russian"></a>
## 🇷🇺 Русский

Автоматизированный пайплайн поиска работы для IT/инфраструктуры. Забирает вакансии с hh.ru и других источников (Habr, Telegram-каналы), фильтрует их двухэтапной LLM‑обработкой (**OpenRouter / `nvidia/nemotron-3.5-lightning:free`** — бесплатная облачная модель, локального Ollama не требуется) и присылает в Telegram карточки финалистов. Сопроводительное письмо генерируется **только после нажатия «✅ Одобрить»** (deep-оценка с учётом языка вакансии и контекста письма), чтобы не тратить LLM-слои на нерелевантные вакансии. Если HH API недоступен, сбор пропускается без добавления выдуманных вакансий. Синтетические карточки доступны только в явном демо-режиме.

Вам остаётся нажать **✅ Одобрить** или **⏭️ Скип**.

После нажатия **✅ Одобрить** бот запускает deep-оценку (stage 2) именно для этой вакансии: подставляет её в контекст (полное описание, стек, ссылку), пишет сопроводительное письмо на языке самой вакансии и отправляет его вам в чат. После **⏭️ Скип** — ничего не генерируется.

> **Нет токена HH?** Для реального сбора нужен действующий доступ к API HH. При недоступности источника цикл пропускается, а фиктивные вакансии в рабочую базу не добавляются. Для проверки доставки есть отдельный `--demo`.

### Как это работает

1. **Сбор** — адаптеры находятся в `modules/sources/`. HH.ru использует API и требует действующий доступ; Habr Career требует активированное OAuth-приложение и `HABR_ACCESS_TOKEN`; сбор из Telegram включается отдельно и требует Telethon credentials. Недоступный источник пропускается, а не заменяется фиктивными вакансиями.
2. **Дедупликация** — `database.py` хранит ID вакансий в SQLite, поэтому дубликаты не приходят повторно.
3. **Двухэтапная фильтрация** —
   * **Этап 1 (быстрый)** — `nvidia/nemotron-3.5-lightning:free` (OpenRouter) проверяет вакансию по жёсткому списку стоп‑слов и промпту релевантности → `{"relevant": true/false}`.
   * **Этап 2 (глубокий)** — `nvidia/nemotron-3.5-lightning:free` (OpenRouter) сопоставляет вакансию с полным резюме из `RESUME_URL` (по умолчанию `https://danarieel.github.io`, используется как эталон), ставит оценку **1–10** и пишет вердикт (плюсы/минусы). Сопроводительное письмо (на языке вакансии, с учётом контекста и без «ловушек» работодателя) генерируется отдельно — после нажатия **✅ Одобрить**.
4. **Telegram** — `bot.py` (aiogram 3) отправляет карточку с названием, компанией, оценкой, вердиктом и кнопками.

### Плагин источников (мульти-источники)

Архитектура не жёстко привязана к одному источнику. Фреймворк в `modules/sources/`:

- `BaseSource` — абстрактный источник с `fetch_vacancies(query, page, per_page, **extra)`, интегрирован с `RateLimiter` (токен‑бакет), ретраями (tenacity) и `CircuitBreaker` (авто‑восстановление).
- Источники регистрируются декоратором `@register_source`, доступны через `_SOURCE_REGISTRY` / `get_source(key)` / `list_sources()`.
- `harvest_all_sources(db, sources)` перебирает выбранные источники и для каждого запускает полный цикл stage1 → stage2 → Telegram, с дедупликацией и сохранением.

Запуск сбора только по нужным источникам:

```bash
python main.py --once --sources hh
python main.py --once --sources habr
python main.py --once --sources all
```

### Быстрый старт

```bash
git clone https://github.com/danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # укажите TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID и, при необходимости, TELEGRAM_PROXY
python main.py
```

Бот использует **OpenRouter** по умолчанию (локальный Ollama не нужен). Укажите бесплатный API-ключ в `.env`:

```bash
export OPENROUTER_API_KEY=...  # get free key at https://openrouter.ai
```

Для локального Ollama: `USE_OPENROUTER=false` и `ollama pull qwen3.5:9b`.

Если `api.telegram.org` недоступен из вашей сети, укажите `TELEGRAM_PROXY` (прокси для Telegram Bot API):

```bash
TELEGRAM_PROXY=http://user:pass@host:port
# или socks5://host:port
```

Без `TELEGRAM_PROXY` бот будет пытаться подключиться напрямую и может ловить `Request timeout` (особенно в сетях с фильтрацией Telegram).

### Демо / тестирование без токена hh.ru

Без `HH_ACCESS_TOKEN` реальный сбор HH может быть недоступен. Обычный сбор не создаёт выдуманные вакансии. Для проверки Telegram-доставки используйте отдельный демо-режим:

```bash
python main.py --demo      # вставить + отправить синтетические карточки
python main.py --check     # диагностика подключения / модели
python main.py --once      # один цикл сбора реальных вакансий
```

### Команды

| Команда | Описание |
|---------|----------|
| `/start` | Приветствие и сохранение чата |
| `/help` | Полный справочник команд |
| `/status` | Список текущих `new` / `sent` вакансий |
| `/rejected` | Недавно отклонённые вакансии с причинами |
| `/stats` | Статистика базы (new/sent/approved/skipped/rejected) |
| `/approve <id>` | Пометить как одобренную и сгенерировать сопроводительное письмо |
| `/skip <id>` | Пометить как пропущенную |

### Структура проекта

```
job-hunter/
├── main.py                 # точка входа + фоновый цикл сбора
├── config.py               # настройки (env, пути к промптам)
├── bot.py                  # бот на aiogram 3
├── pyproject.toml          # упаковка + конфиг ruff
├── Makefile                # install / test / lint / check
├── requirements.txt
├── .env.example
├── Dockerfile-ollama       # закреплённый non-root образ Ollama
├── docker-compose.yml      # бот + опциональный профиль Ollama
├── .github/workflows/ci.yml
├── modules/
│   ├── database.py         # SQLite: дедуп + статусы
│   ├── hunter.py           # сбор + фильтрация OpenRouter
│   ├── sources/
│   │   ├── __init__.py     # BaseSource, RateLimiter, CircuitBreaker, registry
│   │   ├── hh.py           # адаптер hh.ru
│   │   └── habr.py         # адаптер habr.com
│   │   └── prompts/
│   │       ├── stage1_9b.md
│   │       └── stage2_9b.md
│   └── verify.py           # self-verification suite
└── tests/
    ├── test_database.py
    ├── test_hunter.py
    └── test_sources.py
```

### Опционально: Telegram-каналы

Сбор Telegram-каналов отключён по умолчанию. Чтобы включить публичные каналы из `TG_CHANNELS`:

```env
USE_TELEGRAM_CHANNELS=true
TELEGRAM_API_ID=123456
TELEGRAM_API_HASH=your_hash
TELEGRAM_PHONE=+79990000000
```

Ключи получаются на [my.telegram.org](https://my.telegram.org). При первом запуске потребуется ввести код входа; после этого создаётся файл `.tg_session`.

### Docker

```bash
cp .env.example .env
# Set TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID and OPENROUTER_API_KEY.
docker compose up -d --build
docker compose logs -f bot
```

For local Ollama, set `USE_OPENROUTER=false` in `.env` and start the optional service:

```bash
docker compose --profile local-ollama up -d --build
docker compose exec ollama ollama pull qwen3.5:9b
```

The bot runs as a non-root user. SQLite data and the Telethon session are stored in the persistent `job_hunter_data` volume. The Ollama model cache uses the separate `ollama_data` volume.

### Лицензия

MIT © danarieel
