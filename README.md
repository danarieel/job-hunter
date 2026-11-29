# Job Hunter — AI Career Agent

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![aiogram](https://img.shields.io/badge/aiogram-3.x-2AABEE)](https://docs.aiogram.dev/)
[![OpenRouter](https://img.shields.io/badge/OpenRouter-free-blue)](https://openrouter.ai/)
[![License](https://img.shields.io/badge/License-MIT-green)](https://github.com/danarieel)

**🌐 Languages / Языки:** [English](#english) · [Русский](#russian)

---

<a id="english"></a>
## 🇬🇧 English

An automated job‑hunting pipeline for IT/infrastructure roles. It fetches vacancies from hh.ru, filters them with a two‑stage LLM pipeline (**OpenRouter / `meta-llama/llama-3.1-8b-instruct:free`** — free cloud model, no local Ollama needed), and sends finalists to Telegram with a ready‑to‑send cover letter. You only tap **✅ Approve** or **⏭️ Skip**.

### How it works

1. **Scraping** — `hunter.py` queries the hh.ru API across your search list (SRE, Infrastructure, L2, SysAdmin Linux, DevOps remote, etc.) with `experience=between1And3` and `schedule=remote`.
2. **Deduplication** — `database.py` stores vacancy IDs in SQLite, so no duplicate ever reaches you.
3. **Two‑stage filtering** —
   * **Stage 1 (fast)** — meta-llama/llama-3.1-8b-instruct:free (OpenRouter) checks the vacancy against a hard stop‑word list and a relevance prompt → `{"relevant": true/false}`.
   * **Stage 2 (deep)** — meta-llama/llama-3.1-8b-instruct:free (OpenRouter) compares the vacancy against your full resume from `RESUME_URL` (default `https://danarieel.github.io`, used as the ideal benchmark), assigns a score **1–10**, writes a pros/cons verdict, and generates a cover letter → `{"score": 7, "verdict": "...", "cover_letter": "..."}`.
4. **Telegram delivery** — `bot.py` (aiogram 3) posts a card with title, company, score, verdict, cover letter and inline buttons.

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

Make sure Ollama is running and the model is pulled:

```bash
export OPENROUTER_API_KEY=...  # get free key at https://openrouter.ai
```

### Commands

| Command | Description |
|---------|-------------|
| `/start` | Greeting + usage hint |
| `/status` | List current `new` / `sent` vacancies |
| `/approve <id>` | Mark as approved |
| `/skip <id>` | Mark as skipped |

### Project layout

```
job-hunter/
├── main.py                 # entry point + background harvest loop
├── config.py               # all settings (env, prompt paths)
├── bot.py                  # aiogram 3 bot
├── requirements.txt
├── .env.example
├── docker-compose.yml      # bot service (OpenRouter) + optional ollama profile
├── modules/
│   ├── database.py         # SQLite: dedup + statuses
│   ├── hunter.py           # hh.ru fetch + Ollama filtering
│   └── prompts/
│       ├── stage1_9b.md
│       └── stage2_9b.md
└── tests/
    └── test_database.py
```
<a id="russian"></a>
## 🇷🇺 Русский

Автоматизированный пайплайн поиска работы для IT/инфраструктуры. Забирает вакансии с hh.ru, фильтрует их двухэтапной LLM‑обработкой (**OpenRouter / `meta-llama/llama-3.1-8b-instruct:free`** — бесплатная облачная модель, локального Ollama не требуется) и присылает в Telegram только финалистов с готовым сопроводительным письмом. Вам остаётся нажать **✅ Одобрить** или **⏭️ Скип**.

### Как это работает

1. **Сбор** — `hunter.py` опрашивает API hh.ru по вашему списку запросов (SRE, Infrastructure, L2, SysAdmin Linux, DevOps remote и т.д.) с `experience=between1And3` и `schedule=remote`.
2. **Дедупликация** — `database.py` хранит ID вакансий в SQLite, поэтому дубликаты не приходят повторно.
3. **Двухэтапная фильтрация** —
   * **Этап 1 (быстрый)** — meta-llama/llama-3.1-8b-instruct:free (OpenRouter) проверяет вакансию по жёсткому списку стоп‑слов и промпту релевантности → `{"relevant": true/false}`.
   * **Этап 2 (глубокий)** — meta-llama/llama-3.1-8b-instruct:free (OpenRouter) сопоставляет вакансию с полным резюме из `RESUME_URL` (по умолчанию `https://danarieel.github.io`, используется как эталон), ставит оценку **1–10**, пишет вердикт (плюсы/минусы) и генерирует сопроводительное письмо → `{"score": 7, "verdict": "...", "cover_letter": "..."}`.
4. **Telegram** — `bot.py` (aiogram 3) отправляет карточку с названием, компанией, оценкой, вердиктом и кнопками.

### Быстрый старт

```bash
git clone https://github.com/danarieel/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # укажите TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID
python main.py
```

Ollama должна быть запущена, модель скачана:

```bash
export OPENROUTER_API_KEY=...  # get free key at https://openrouter.ai
```

### Команды

| Команда | Описание |
|---------|----------|
| `/start` | Приветствие и подсказка |
| `/status` | Список текущих `new` / `sent` вакансий |
| `/approve <id>` | Пометить как одобренную |
| `/skip <id>` | Пометить как пропущенную |

### Структура проекта

```
job-hunter/
├── main.py                 # точка входа + фоновый цикл сбора
├── config.py               # настройки (env, пути к промптам)
├── bot.py                  # бот на aiogram 3
├── requirements.txt
├── .env.example
├── docker-compose.yml      # бот (OpenRouter) + опциональный ollama
├── modules/
│   ├── database.py         # SQLite: дедуп + статусы
│   ├── hunter.py           # сбор с hh.ru + фильтрация Ollama
│   └── prompts/
│       ├── stage1_9b.md
│       └── stage2_9b.md
└── tests/
    └── test_database.py
```

### Опционально: Telegram‑каналы

По умолчанию собираются только вакансии с hh.ru. Чтобы также читать публичные каналы из `TG_CHANNELS`:

```env
USE_TELEGRAM_CHANNELS=true
TELEGRAM_API_ID=123456
TELEGRAM_API_HASH=your_hash
TELEGRAM_PHONE=+79990000000
```

Ключи получаются на [my.telegram.org](https://my.telegram.org). При первом запуске потребуется ввести код входа; после этого создаётся файл `.tg_session`.

### Docker (только Ollama)

```bash
docker compose up -d
python main.py
```

### Лицензия

MIT © danarieel