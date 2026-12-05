"""Tests for durable Telegram notification delivery."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

import bot as telegram_bot
from modules.database import Database


@pytest.mark.asyncio
async def test_failed_delivery_releases_claim_and_success_is_not_repeated(tmp_path) -> None:
    database = Database(tmp_path / "delivery.sqlite")
    database.init()
    database.add_vacancy(
        {
            "id": "hh:delivery-1",
            "source": "hh",
            "title": "Synthetic Platform Engineer",
            "employer": "Example Systems",
            "url": "https://hh.ru/vacancy/123",
            "description": "Synthetic vacancy",
            "score": 8,
            "verdict": "Synthetic match",
        }
    )
    fake_bot = AsyncMock()
    original_db = telegram_bot.db
    original_bot = telegram_bot.bot_instance
    telegram_bot.db = database
    telegram_bot.bot_instance = fake_bot

    try:
        with patch("bot.config.TELEGRAM_CHAT_ID", "123456"):
            fake_bot.send_message.side_effect = RuntimeError("synthetic transport failure")
            assert await telegram_bot.send_pending_cards() == 0
            assert len(database.get_unnotified()) == 1

            fake_bot.send_message.side_effect = None
            assert await telegram_bot.send_pending_cards() == 1
            assert database.get_unnotified() == []
            assert database.stats()["sent"] == 1

            assert await telegram_bot.send_pending_cards() == 0
            assert fake_bot.send_message.await_count == 2
    finally:
        telegram_bot.db = original_db
        telegram_bot.bot_instance = original_bot


def test_card_formatting_stays_within_telegram_message_limit() -> None:
    card = telegram_bot._format_card(
        {
            "id": "hh:large-card",
            "source": "hh",
            "title": "<" + "T" * 2_000,
            "employer": "E" * 2_000,
            "url": "https://hh.ru/vacancy/" + "1" * 2_000,
            "score": 8,
            "verdict": "&" * 5_000,
            "cover_letter": "L" * 5_000,
        }
    )

    assert len(card) < 4_096
    assert "https://hh.ru/vacancy/" not in card
    assert card.count("<b>") == card.count("</b>")

    expanded_url = "https://hh.ru/vacancy/1?" + "&".join(["a=1"] * 150)
    escaped_url_card = telegram_bot._format_card(
        {
            "id": "hh:escaped-url",
            "source": "hh",
            "title": "Synthetic role",
            "employer": "Example Systems",
            "url": expanded_url,
            "score": 8,
            "verdict": "Synthetic match",
        }
    )
    assert "https://hh.ru/vacancy/" not in escaped_url_card
