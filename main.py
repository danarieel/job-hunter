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


async def main() -> None:
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set (copy .env.example to .env)")

    db = Database(config.DB_PATH)
    db.init()

    bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
    dp = Dispatcher()
    tg_bot.setup(bot, dp, db)

    # Run immediate harvest on start (visible right away)
    added = await _one_harvest(db)
    if added:
        log.info("Initial harvest added %d new vacancies – cards will appear in Telegram", added)

    # Launch continuous harvesting in background
    env_interval = _parse_interval()
    log.info("Starting background harvest every %s seconds", env_interval)
    asyncio.create_task(periodic_harvest(db, env_interval))

    log.info("Starting Telegram polling (auto-reconnect on network errors)...")
    while True:
        try:
            await dp.start_polling(bot)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("Telegram polling crashed: %s", e)
            log.info("Reconnecting in 5 seconds...")
            await asyncio.sleep(5)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        async def _once():
            db = Database(config.DB_PATH)
            db.init()
            await _one_harvest(db)
        asyncio.run(_once())

    elif len(sys.argv) > 1 and sys.argv[1] == "--demo":
        # Demo mode: insert synthetic vacancies directly into the DB and send cards.
        # Useful when hh.ru is blocked (e.g. DDoS-Guard).
        async def _demo():
            db = Database(config.DB_PATH)
            db.init()
            now = datetime.now(timezone.utc).isoformat()
            rows = [
                {
                    "id": "demo_1",
                    "source": "telegram",
                    "title": "SRE / Infrastructure Engineer",
                    "employer": "Cloud Tech Inc.",
                    "url": "https://t.me/demo",
                    "description": "Sample remote SRE role requiring Linux, Docker, PostgreSQL, Grafana, Python, n8n, Ollama.",
                    "score": 8,
                    "verdict": "Good match — strong devops skills, fits remote schedule.",
                    "cover_letter": "Hi! I found your posting. I have 4+ years infra experience, love Linux/Docker/Grafana, and am ready to help with infrastructure ops. Please review.",
                    "status": "new",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "id": "demo_2",
                    "source": "telegram",
                    "title": "DevOps Engineer (Linux)",
                    "employer": "AWS Remote Team",
                    "url": "https://t.me/demo2",
                    "description": "Remote DevOps engineer handling CI/CD pipelines on AWS, Linux servers.",
                    "score": 7,
                    "verdict": "Strong fit — DevOps + Linux, matches remote schedule.",
                    "cover_letter": "Hello! Your DevOps job listing caught my eye. I have extensive experience with Linux, Docker, Kubernetes, and AWS. Ready to jump in remotely.",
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
            sent = await tg_bot.send_pending_cards()
            log.info("Demo sent %d cards to Telegram", sent)
            await bot.session.close()
        asyncio.run(_demo())

    else:
        asyncio.run(main())
