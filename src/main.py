#!/usr/bin/env python3
"""Entry point for Job Hunter AI Career Agent."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession

import bot as tg_bot
from configs import config
from modules import hunter
from modules.database import Database
from modules.security import mask_text
from modules.verify import run_all_verifications

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("main")


def _parse_interval() -> int:
    """Read HARVEST_INTERVAL env var, default 900 (15 min)."""
    try:
        interval = int(config.HARVEST_INTERVAL or "900")
    except (ValueError, TypeError):
        return 900
    return interval if interval > 0 else 900


async def _one_harvest(db: Database, sources: list[str] | None = None) -> int:
    """Run one adapter-backed harvest cycle and deliver resulting cards."""
    try:
        selected = None if not sources or sources == ["all"] else sources
        log.info("Starting harvest cycle (sources=%s)...", selected or "all")
        added = await hunter.harvest_all_sources(db, sources=selected)
        sent = await tg_bot.send_pending_cards()
        log.info("Harvest done: added %d new, sent %d cards to Telegram", added, sent)
        return added
    except Exception as exc:
        log.error("Harvest cycle failed: %s", mask_text(str(exc)))
        return 0


async def periodic_harvest(db: Database, interval: int = 900, sources: list[str] | None = None) -> None:
    """Background task: periodically fetch & filter vacancies, then push cards.
    interval is seconds between cycles (default 900 = 15 min)."""
    while True:
        try:
            await _one_harvest(db, sources=sources)
        except Exception as exc:
            log.error("Harvest loop error: %s", mask_text(str(exc)))
        log.info("Sleeping %ss until next harvest cycle", interval)
        await asyncio.sleep(interval)


async def _run_checks() -> None:
    """Run read-only connectivity checks without creating or changing the database."""
    log.info("Running checks...")

    if not config.TELEGRAM_BOT_TOKEN:
        log.error("TELEGRAM_BOT_TOKEN is not configured")
    else:
        try:
            import httpx

            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(
                    f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/getMe"
                )
                response.raise_for_status()
                payload = response.json()
            if isinstance(payload, dict) and payload.get("ok"):
                username = payload.get("result", {}).get("username", "unknown")
                log.info("Telegram bot @%s is online", username)
            else:
                log.warning("Telegram API returned an unsuccessful response")
        except Exception as exc:
            log.warning("Telegram API check failed: %s", mask_text(str(exc)))

    try:
        owner_chat_id = int(config.TELEGRAM_CHAT_ID)
        if owner_chat_id <= 0:
            raise ValueError
        log.info("Private owner chat ID is configured")
    except (TypeError, ValueError):
        log.error("TELEGRAM_CHAT_ID must be a positive private-chat ID")

    if config.USE_OPENROUTER:
        if not config.OPENROUTER_API_KEY:
            log.error("OPENROUTER_API_KEY is required when USE_OPENROUTER=true")
        else:
            try:
                import httpx

                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.get(
                        f"{config.OPENROUTER_BASE_URL}/models",
                        headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"},
                    )
                    response.raise_for_status()
                log.info("OpenRouter API is reachable")
            except Exception as exc:
                log.warning("OpenRouter check failed: %s", mask_text(str(exc)))
    else:
        try:
            import httpx

            tags_url = config.OLLAMA_URL.rsplit("/api/", 1)[0] + "/api/tags"
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(tags_url)
                response.raise_for_status()
                payload = response.json()
            models = [
                model.get("name")
                for model in payload.get("models", [])
                if isinstance(model, dict)
            ]
            log.info("Ollama is reachable; models: %s", models)
        except Exception as exc:
            log.warning("Ollama check failed: %s", mask_text(str(exc)))

    try:
        from modules.sources import get_source

        source = get_source("hh")
        async with source:
            vacancies = await source.search("DevOps", per_page=1)
        log.info("HH API is reachable; returned %d sample vacancies", len(vacancies))
    except Exception as exc:
        log.warning("HH API check failed: %s", mask_text(str(exc)))


def _validate_owner_chat_id() -> int:
    """Return the configured private owner chat ID or fail with a safe message."""
    try:
        owner_chat_id = int(config.TELEGRAM_CHAT_ID)
    except (TypeError, ValueError):
        raise SystemExit("TELEGRAM_CHAT_ID must be a positive private-chat ID") from None
    if owner_chat_id <= 0:
        raise SystemExit("TELEGRAM_CHAT_ID must be a positive private-chat ID")
    return owner_chat_id


async def main(sources: list[str] | None = None) -> None:
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set (copy .env.example to .env)")
    _validate_owner_chat_id()

    db = Database(config.DB_PATH)
    db.init()

    bot = Bot(
        token=config.TELEGRAM_BOT_TOKEN,
        session=AiohttpSession(proxy=config.TELEGRAM_PROXY) if config.TELEGRAM_PROXY else None,
    )
    dp = Dispatcher()
    tg_bot.setup(bot, dp, db)

    # Start polling in background so bot session is active for send_pending_cards.
    # aiogram's start_polling loops internally (including reconnect on transient
    # errors), so we must NOT wrap it in wait_for — cancelling the task would tear
    # down the polling loop.
    poll_task = asyncio.create_task(dp.start_polling(bot, drop_pending_updates=True))
    periodic_task: asyncio.Task | None = None
    try:
        await asyncio.sleep(3)
        if poll_task.done():
            await poll_task
            raise RuntimeError("Telegram polling stopped before the first harvest")

        added = await _one_harvest(db, sources=sources)
        if added:
            log.info("Initial harvest added %d vacancies", added)

        interval = _parse_interval()
        log.info("Starting background harvest every %s seconds", interval)
        periodic_task = asyncio.create_task(
            periodic_harvest(db, interval, sources=sources)
        )
        await poll_task
    finally:
        tasks = [task for task in (periodic_task, poll_task) if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()



def cli() -> None:
        parser = argparse.ArgumentParser(description="Job Hunter AI Career Agent")
        parser.add_argument("--sources", nargs="+", default=None,
                            choices=["hh", "telegram", "all"],
                            help="Which sources to harvest (default: all)")
        parser.add_argument("--verify", action="store_true", help="Run verification suite and exit")
        args, _ = parser.parse_known_args(sys.argv[1:])

        if args.verify:
            report = asyncio.run(run_all_verifications())
            print(report.summary())
            sys.exit(0 if report.passed else 1)

        if "--check" in sys.argv:
            log.info("Running --check diagnostics...")
            asyncio.run(_run_checks())
            sys.exit(0)

        if "--once" in sys.argv:
            async def _once():
                db = Database(config.DB_PATH)
                db.init()
                await _one_harvest(db, sources=args.sources)
            asyncio.run(_once())
            sys.exit(0)

        if "--demo" in sys.argv:
            async def _demo():
                _validate_owner_chat_id()
                if not config.TELEGRAM_BOT_TOKEN:
                    raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
                with tempfile.TemporaryDirectory(prefix="job-hunter-demo-") as temp_dir:
                    db = Database(str(Path(temp_dir) / "demo.sqlite"))
                    db.init()
                    now = datetime.now(timezone.utc).isoformat()
                    synthetic = hunter.generate_synthetic_vacancies(per_query=1, seed=1)
                    for vacancy in synthetic[:2]:
                        db.add_vacancy({
                            "id": vacancy["id"],
                            "source": vacancy["source"],
                            "title": vacancy["title"],
                            "employer": vacancy["employer"],
                            "url": vacancy["url"],
                            "description": vacancy["description"],
                            "score": 7,
                            "verdict": f"Demo: strong infrastructure fit for {vacancy['title'][:60]}.",
                            "cover_letter": "Synthetic demo cover letter.",
                            "status": "new",
                            "created_at": now,
                            "updated_at": now,
                        })

                    demo_bot = Bot(
                        token=config.TELEGRAM_BOT_TOKEN,
                        session=(
                            AiohttpSession(proxy=config.TELEGRAM_PROXY)
                            if config.TELEGRAM_PROXY
                            else None
                        ),
                    )
                    dispatcher = Dispatcher()
                    tg_bot.setup(demo_bot, dispatcher, db)
                    polling_task = asyncio.create_task(
                        dispatcher.start_polling(demo_bot, drop_pending_updates=True)
                    )
                    try:
                        await asyncio.sleep(3)
                        sent = await tg_bot.send_pending_cards()
                        log.info("Demo sent %d synthetic cards", sent)
                    finally:
                        polling_task.cancel()
                        await asyncio.gather(polling_task, return_exceptions=True)
                        await demo_bot.session.close()

            asyncio.run(_demo())
            sys.exit(0)

        asyncio.run(main(args.sources))



if __name__ == "__main__":
    cli()
