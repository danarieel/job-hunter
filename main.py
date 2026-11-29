#!/usr/bin/env python3
"""Entry point for Job Hunter AI Career Agent."""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

# Ensure project root is on path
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


def _parse_interval() -> int:
    """Read HARVEST_INTERVAL env var, default 900 (15 min)."""
    try:
        return int(config.HARVEST_INTERVAL or "900")
    except (ValueError, TypeError):
        return 900


async def _harvest_once() -> int:
    """Run a single harvest cycle once and return count (used by --once mode)."""
    db = Database(config.DB_PATH)
    db.init()
    return await _one_harvest(db)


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
        asyncio.run(_harvest_once())
    else:
        asyncio.run(main())
