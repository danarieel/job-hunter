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


async def periodic_harvest(db: Database, interval: int = 3600) -> None:
    """Background task: periodically fetch & filter vacancies, then push cards."""
    while True:
        try:
            log.info("Starting harvest cycle...")
            added = await hunter.harvest(db)
            if added:
                sent = await tg_bot.send_pending_cards()
                log.info("Harvest added %d, sent %d cards", added, sent)
        except Exception:
            log.exception("Harvest cycle failed")
        log.info("Sleeping %ss until next harvest", interval)
        await asyncio.sleep(interval)


async def main() -> None:
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set (copy .env.example to .env)")

    db = Database(config.DB_PATH)
    db.init()

    bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
    dp = Dispatcher()
    tg_bot.setup(bot, dp, db)

    # Launch continuous harvesting in background
    asyncio.create_task(periodic_harvest(db))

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
    asyncio.run(main())