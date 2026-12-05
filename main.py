#!/usr/bin/env python3
"""Entry point for Job Hunter AI Career Agent."""
from __future__ import annotations

import argparse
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

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession

import bot as tg_bot
import config
from modules import hunter
from modules.database import Database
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
        log.warning("Invalid HARVEST_INTERVAL; using 900 seconds")
        return 900
    if interval <= 0:
        log.warning("HARVEST_INTERVAL must be positive; using 900 seconds")
        return 900
    return interval


async def _one_harvest(db: Database, sources: list[str] | None = None) -> int:
    """Run a single harvest cycle, log details, return number of added vacancies."""
    try:
        log.info("Starting harvest cycle (sources=%s)...", sources or "all")
        added = await hunter.harvest_all_sources(db, sources or ["all"])
        sent = await tg_bot.send_pending_cards()
        log.info("Harvest done: added %d new, sent %d cards to Telegram", added, sent)
        return added
    except Exception:
        log.exception("Harvest cycle failed")
        return 0


async def periodic_harvest(db: Database, interval: int = 900, sources: list[str] | None = None) -> None:
    """Background task: periodically fetch & filter vacancies, then push cards.
    interval is seconds between cycles (default 900 = 15 min)."""
    while True:
        try:
            await _one_harvest(db, sources=sources)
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
    if config.USE_OPENROUTER:
        if not config.OPENROUTER_API_KEY:
            log.error("USE_OPENROUTER=true but OPENROUTER_API_KEY is not configured")
        else:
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
                        headers={
                            "Authorization": f"Bearer {config.OPENROUTER_API_KEY}"
                        },
                        timeout=10,
                    )
                    resp.raise_for_status()
                    log.info("OpenRouter API reachable, model config OK")
            except Exception as e:
                log.warning("Could not contact OpenRouter API: %s", e)
    else:
        try:
            import httpx

            ollama_base_url = config.OLLAMA_URL.rsplit("/api/", 1)[0]
            async with httpx.AsyncClient() as tc:
                response = await tc.get(
                    f"{ollama_base_url}/api/tags",
                    timeout=5,
                )
                response.raise_for_status()
                models = response.json().get("models", [])
                model_names = [model.get("name") for model in models]
                log.info("Ollama reachable, models: %s", model_names)
        except Exception as e:
            log.warning("Ollama not reachable: %s", e)

    # HH API authentication and reachability
    try:
        from modules.sources import get_source

        async with get_source("hh") as source:
            headers = await source._auth_headers()
            if headers is None:
                log.warning("HH credentials are not configured")
            else:
                response = await source._client.get(
                    f"{source.BASE_URL}/vacancies",
                    params={"per_page": 1, "page": 0},
                    headers=headers,
                )
                response.raise_for_status()
                log.info("HH API authentication and connectivity are OK")
    except Exception as e:
        log.warning("HH API check failed: %s", e)


async def main(args: argparse.Namespace | None = None) -> None:
    """Start the bot and harvesting worker.

    ``args`` is optional for programmatic use; CLI arguments are passed explicitly
    by the module entry point instead of relying on a module-global variable.
    """
    sources = args.sources if args is not None else None
    if sources and "habr" in sources:
        raise SystemExit(
            "Habr Career API requests must be explicitly user-initiated; "
            "use --once --sources habr instead of the recurring bot."
        )
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set (copy .env.example to .env)")
    try:
        chat_id = int(config.TELEGRAM_CHAT_ID)
        if chat_id <= 0:
            raise ValueError
    except (TypeError, ValueError):
        raise SystemExit(
            "TELEGRAM_CHAT_ID must be a positive private-chat ID"
        ) from None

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
    await asyncio.sleep(3)  # give session time to initialize

    # Run immediate harvest on start (visible right away)
    added = await _one_harvest(db)
    if added:
        log.info("Initial harvest added %d new vacancies – cards will appear in Telegram", added)

    # Launch continuous harvesting in background
    env_interval = _parse_interval()
    log.info("Starting background harvest every %s seconds", env_interval)
    harvest_task = asyncio.create_task(periodic_harvest(db, env_interval, sources=sources))

    # Keep the background worker tied to the polling lifecycle and close the HTTP
    # session on every exit path (SIGTERM, polling failure, or cancellation).
    try:
        await poll_task
    finally:
        harvest_task.cancel()
        try:
            await harvest_task
        except asyncio.CancelledError:
            pass
        await bot.session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Job Hunter AI Career Agent")
    parser.add_argument("--sources", nargs="+", default=None,
                        choices=["hh", "habr", "telegram", "all"],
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
        # Demo mode: insert synthetic vacancies directly into the DB and send cards.
        async def _demo():
            if not config.TELEGRAM_BOT_TOKEN:
                raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
            try:
                chat_id = int(config.TELEGRAM_CHAT_ID)
                if chat_id <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise SystemExit(
                    "TELEGRAM_CHAT_ID must be a positive private-chat ID"
                ) from None
            db = Database(config.DB_PATH)
            db.init()
            now = datetime.now(timezone.utc).isoformat()
            # Demo mode: generate synthetic vacancies from configured queries (works without HH API).
            synthetic = hunter.generate_synthetic_vacancies(per_query=1, seed=1)
            rows = []
            for v in synthetic[:2]:
                rows.append({
                    "id": v["id"],
                    "source": v["source"],
                    "title": v["title"],
                    "employer": v["employer"],
                    "url": v["url"],
                    "description": v["description"],
                    "score": 7,
                    "verdict": f"Demo: strong infra fit for {v['title'][:60]}.",
                    "cover_letter": (
                        "Здравствуйте! (Демо-режим) Откликаюсь на позицию. "
                        "В моём резюме: Linux, Docker, PostgreSQL, Grafana, Python, n8n, Ollama; "
                        "SQL, Bash, Git, CI/CD. Опыт в L2 Support & Operations и Fintech/Web3/SOC. "
                        "Готов обсудить детали."
                    ),
                    "status": "new",
                    "created_at": now,
                    "updated_at": now,
                })
            for row in rows:
                db.add_vacancy(row)
            bot = Bot(
                token=config.TELEGRAM_BOT_TOKEN,
                session=AiohttpSession(proxy=config.TELEGRAM_PROXY) if config.TELEGRAM_PROXY else None,
            )
            dp = Dispatcher()
            tg_bot.setup(bot, dp, db)
            task = asyncio.create_task(dp.start_polling(bot, drop_pending_updates=True))
            try:
                await asyncio.sleep(3)
                sent = await tg_bot.send_pending_cards()
                log.info("Demo sent %d cards to Telegram", sent)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await bot.session.close()
        asyncio.run(_demo())
        sys.exit(0)

    asyncio.run(main(args))
