#!/usr/bin/env python3
"""Entry point for Job Hunter AI Career Agent."""
from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import config
from modules.database import Database
from modules import hunter
import bot as tg_bot

from aiogram import Bot, Dispatcher

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("main")


def _parse_interval() -> int:
    """Read HARVEST_INTERVAL env var, default 900 (15 min)."""
    try:
        return int(config.HARVEST_INTERVAL or "900")
    except (ValueError, TypeError):
        return 900


async def _one_harvest(db: Database) -> int:
    """Run a single harvest cycle, log details, return number of added vacancies."""
    try:
        log.info("Starting harvest cycle...")
        added = await hunter.harvest(db)
        sent = await tg_bot.send_pending_cards()
        log.info("Harvest done: added %d new, sent %d cards to Telegram", added, sent)
        return added
    except Exception:
        log.exception("Harvest cycle failed")
        return 0


async def periodic_harvest(db: Database, interval: int = 900) -> None:
    """Background task: periodically fetch & filter vacancies, then push cards.
    interval is seconds between cycles (default 900 = 15 min)."""
    while True:
        try:
            await _one_harvest(db)
        except Exception:
            log.exception("Harvest loop error")
        log.info("Sleeping %ss until next harvest cycle", interval)
        await asyncio.sleep(interval)


async def _run_checks() -> None:
    """Run health checks: Telegram token, OpenRouter / Ollama connectivity, HH API status."""
    log.info("Running checks...")

    db = Database(config.DB_PATH)
    db.init()

    # Telegram bot token
    if not config.TELEGRAM_BOT_TOKEN:
        log.error("TELEGRAM_BOT_TOKEN not configured")
    else:
        try:
            import httpx
            async with httpx.AsyncClient() as tc:
                r = await tc.get(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/getMe", timeout=10)
                r.raise_for_status()
                data = r.json()
                if data.get("ok"):
                    me = data.get("result", {})
                    log.info("Telegram bot @%s is online", me.get("username"))
                else:
                    log.warning("Telegram API returned error: %s", data)
        except Exception as e:
            log.warning("Could not contact Telegram API: %s", e)

    # OpenRouter / Ollama connectivity
    if config.USE_OPENROUTER and config.OPENROUTER_API_KEY:
        try:
            import httpx
            async with httpx.AsyncClient() as tc:
                resp = await tc.post(
                    f"{config.OPENROUTER_BASE_URL}/chat/completions",
                    json={
                        "model": config.OPENROUTER_MODEL_STAGE1,
                        "messages": [{"role": "user", "content": "ping"}],
                        "temperature": 0,
                        "max_tokens": 1,
                    },
                    headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"},
                    timeout=10,
                )
                if resp.status_code == 200:
                    log.info("OpenRouter API reachable, model config OK")
                else:
                    log.warning("OpenRouter returned HTTP %s", resp.status_code)
        except Exception as e:
            log.warning("Could not contact OpenRouter API: %s", e)
    else:
        try:
            import httpx
            async with httpx.AsyncClient() as tc:
                r = await tc.get("http://localhost:11434/api/tags", timeout=5)
                r.raise_for_status()
                data = r.json()
                models = data.get("models", [])
                model_names = [m.get("name") for m in models]
                log.info("Ollama reachable, models: %s", model_names)
        except Exception as e:
            log.warning("Ollama not reachable (is docker compose up?): %s", e)

    # HH token presence
    try:
        from modules.hunter import _get_hh_token
        tok = await _get_hh_token()
        if tok:
            log.info("HH env token is present (will use unless revoked)")
        else:
            log.warning("HH token not available – hh.ru harvest will return 0 until token is set")
    except Exception as e:
        log.warning("HH token check failed: %s", e)


async def main() -> None:
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set (copy .env.example to .env)")

    db = Database(config.DB_PATH)
    db.init()

    bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
    dp = Dispatcher()
    tg_bot.setup(bot, dp, db)

    # Start polling in background so bot session is active for send_pending_cards
    async def _poll():
        while True:
            try:
                await dp.start_polling(bot)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.exception("Telegram polling crashed: %s", e)
                log.info("Reconnecting in 5 seconds...")
                await asyncio.sleep(5)

    poll_task = asyncio.create_task(_poll())
    await asyncio.sleep(3)  # give session time to initialize

    # Run immediate harvest on start (visible right away)
    added = await _one_harvest(db)
    if added:
        log.info("Initial harvest added %d new vacancies – cards will appear in Telegram", added)

    # Launch continuous harvesting in background
    env_interval = _parse_interval()
    log.info("Starting background harvest every %s seconds", env_interval)
    asyncio.create_task(periodic_harvest(db, env_interval))

    # Keep running
    await poll_task


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--check":
        log.info("Running --check diagnostics...")
        asyncio.run(_run_checks())
        sys.exit(0)

    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        async def _once():
            db = Database(config.DB_PATH)
            db.init()
            await _one_harvest(db)
        asyncio.run(_once())

    elif len(sys.argv) > 1 and sys.argv[1] == "--demo":
        # Demo mode: insert synthetic vacancies directly into the DB and send cards.
        async def _demo():
            db = Database(config.DB_PATH)
            db.init()
            now = datetime.now(timezone.utc).isoformat()
            rows = [
                {
                    "id": "demo_1",
                    "source": "demo",
                    "title": "SRE / Infrastructure Engineer",
                    "employer": "Cloud Tech Inc.",
                    "url": "",
                    "description": "Sample remote SRE role requiring Linux, Docker, PostgreSQL, Grafana, Python, n8n, Ollama.",
                    "score": 8,
                    "verdict": "Good match — strong devops skills, fits remote schedule.",
                    "cover_letter": "Здравствуйте! Откликаюсь на вашу SRE-вакансию. По моему резюме: Linux, Docker, PostgreSQL, Grafana, Python, n8n, Ollama; опыт в L2 Support & Operations и переход в Infrastructure & AI Ops. Готов обсудить детали.",
                    "status": "new",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "id": "demo_2",
                    "source": "demo",
                    "title": "DevOps Engineer (Linux)",
                    "employer": "AWS Remote Team",
                    "url": "",
                    "description": "Remote DevOps engineer handling CI/CD pipelines on AWS, Linux servers.",
                    "score": 7,
                    "verdict": "Strong fit — DevOps + Linux, matches remote schedule.",
                    "cover_letter": "Здравствуйте! Откликаюсь на DevOps-вакансию. По резюме: Linux, Docker, PostgreSQL, Grafana, Python, n8n, Ollama; SQL, Bash, Git, CI/CD. Опыт в fintech/Web3/SOC. Готов к удалённой работе.",
                    "status": "new",
                    "created_at": now,
                    "updated_at": now,
                },
            ]
            for row in rows:
                db.add_vacancy(row)
            bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
            dp = Dispatcher()
            tg_bot.setup(bot, dp, db)
            task = asyncio.create_task(dp.start_polling(bot))
            await asyncio.sleep(3)  # let session initialize
            sent = await tg_bot.send_pending_cards()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            await bot.session.close()
            log.info("Demo sent %d cards to Telegram", sent)
        asyncio.run(_demo())

    else:
        asyncio.run(main())
