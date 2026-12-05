"""Tests for the Telegram bot menu buttons and source filtering logic."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from unittest.mock import AsyncMock, patch

import pytest

import bot as tg_bot


def test_main_menu_buttons() -> None:
    """Main menu has correct buttons and callback data."""
    kb = tg_bot._main_menu()
    buttons = []
    for row in kb.inline_keyboard:
        for btn in row:
            buttons.append((btn.text, btn.callback_data))

    assert ("🔎 HH", "menu:source:hh") in buttons
    assert ("💬 Telegram", "menu:source:telegram") in buttons
    assert ("🔄 Все", "menu:source:all") in buttons

    assert ("📋 Вакансии", "menu:vacancies") in buttons
    assert ("📊 Статистика", "menu:stats") in buttons
    assert ("❌ Отклонённые", "menu:rejected") in buttons
    assert ("🤖 AI-чат", "menu:ai") in buttons
    assert ("⚙️ Настройки", "menu:settings") in buttons
    assert ("📖 Помощь и гайд", "menu:help") in buttons


def test_source_modes_valid() -> None:
    assert "all" in tg_bot.SOURCE_MODES
    assert "hh" in tg_bot.SOURCE_MODES
    assert "telegram" in tg_bot.SOURCE_MODES


class _Row(dict):
    pass


def test_filter_by_source_all() -> None:
    rows = [_Row({"source": "hh"}), _Row({"source": "telegram"}), _Row({"source": "hh"})]
    assert len(tg_bot._filter_by_source(rows, "all")) == 3


def test_filter_by_source_hh() -> None:
    rows = [_Row({"source": "hh"}), _Row({"source": "telegram"}), _Row({"source": "hh"})]
    result = tg_bot._filter_by_source(rows, "hh")
    assert len(result) == 2
    assert all(r["source"] == "hh" for r in result)


def test_filter_by_source_telegram() -> None:
    rows = [_Row({"source": "hh"}), _Row({"source": "telegram"}), _Row({"source": "hh"})]
    result = tg_bot._filter_by_source(rows, "telegram")
    assert len(result) == 1
    assert all(r["source"] == "telegram" for r in result)


def test_filter_by_source_synthetic() -> None:
    rows = [_Row({"source": "hh"}), _Row({"source": "synthetic"}), _Row({"source": "hh"})]
    result = tg_bot._filter_by_source(rows, "synthetic")
    assert len(result) == 1
    assert all(r["source"] == "synthetic" for r in result)

def test_filter_by_source_sqlite_row_objects() -> None:
    """sqlite3.Row lacks .get(); filtering must normalise rows to dicts."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE t (source TEXT)")
    conn.execute("INSERT INTO t (source) VALUES ('hh')")
    rows = conn.execute("SELECT source FROM t").fetchall()
    assert not isinstance(rows[0], dict)
    result = tg_bot._filter_by_source(rows, "hh")
    assert len(result) == 1
    assert result[0]["source"] == "hh"


def test_format_card_contains_source_and_score() -> None:
    card = {
        "id": "123",
        "source": "hh",
        "title": "Senior DevOps",
        "employer": "Acme",
        "score": 9,
        "verdict": "Плюсы: стек",
        "cover_letter": "letter text",
        "url": "https://hh.ru/vacancy/123",
    }
    text = tg_bot._format_card(card)
    assert "Senior DevOps" in text
    assert "Acme" in text
    assert "9/10" in text
    assert "Плюсы: стек" in text
    assert "letter text" in text
    assert "https://hh.ru/vacancy/123" in text
    assert "🔵 HH" in text

@pytest.mark.asyncio
async def test_generate_cover_letter_returns_llm_result() -> None:
    """_generate_cover_letter delegates to stage2 and returns the cover letter."""
    with patch("modules.hunter._stage2", new=AsyncMock(return_value={
        "score": 8,
        "verdict": "ok",
        "cover_letter": "Ласкаво, что-то по рынку...",
    })):
        letter = await tg_bot._generate_cover_letter({
            "title": "DevOps",
            "description": "Linux",
            "employer": "Test",
        })
    assert letter == "Ласкаво, что-то по рынку..."


@pytest.mark.asyncio
async def test_generate_cover_letter_empty_when_no_vacancy() -> None:
    """_generate_cover_letter returns empty string for empty vacancy."""
    assert await tg_bot._generate_cover_letter({}) == ""



def test_owner_chat_requires_exact_private_chat_id() -> None:
    with patch("bot.config.TELEGRAM_CHAT_ID", "123456"):
        assert tg_bot._is_allowed_chat(123456, "private") is True
        assert tg_bot._is_allowed_chat(123456, "group") is False
        assert tg_bot._is_allowed_chat(-123456, "private") is False
        assert tg_bot._is_allowed_chat(999999, "private") is False

    with patch("bot.config.TELEGRAM_CHAT_ID", "CHANGE_ME"):
        assert tg_bot._is_allowed_chat(123456, "private") is False


def test_format_card_uses_canonical_hh_url_and_escapes_untrusted_html() -> None:
    card = tg_bot._format_card({
        "id": "hh:12345",
        "source": "hh",
        "title": "<img src=x onerror=alert(1)>",
        "employer": "Acme & Co",
        "score": "8",
        "verdict": "<b>untrusted</b>",
        "cover_letter": "hello <script>alert(1)</script>",
        "url": "https://hh.ru/vacancy/12345",
    })

    assert "https://hh.ru/vacancy/12345" in card
    assert "<img" not in card
    assert "<script>" not in card
    assert "&lt;img" in card
    assert "&lt;b&gt;untrusted&lt;/b&gt;" in card


def test_format_card_rejects_unsafe_urls_and_malformed_scores() -> None:
    card = tg_bot._format_card({
        "id": "not-a-number",
        "source": "telegram",
        "title": "Synthetic role",
        "employer": "Synthetic Corp",
        "score": "<b>10</b>",
        "url": "javascript:alert(1)",
    })

    assert "javascript:" not in card
    assert "href=" not in card
    assert "<b>10</b>" not in card
    assert "—/10" in card



def test_safe_url_rejects_host_spoofing_and_credentials() -> None:
    assert tg_bot._safe_url("https://hh.ru.evil.example/vacancy/1", "hh") == ""
    assert tg_bot._safe_url("https://user:password@hh.ru/vacancy/1", "hh") == ""
    assert tg_bot._safe_url("http://hh.ru/vacancy/1", "hh") == ""


def test_score_value_rejects_invalid_values() -> None:
    assert tg_bot._score_value(8) == 8
    assert tg_bot._score_value("7") == 7
    assert tg_bot._score_value(True) is None
    assert tg_bot._score_value("<b>10</b>") is None
    assert tg_bot._score_value(11) is None


@pytest.mark.asyncio
async def test_send_pending_cards_does_not_send_already_sent_vacancy(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from modules.database import Database

    database = Database(tmp_path / "telegram-delivery.sqlite")
    database.init()
    vacancy = {
        "id": "telegram-delivery-once",
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Synthetic Corp",
        "url": "https://hh.ru/vacancy/123",
        "score": 8,
    }
    assert database.add_vacancy(vacancy) is True
    fake_bot = type("FakeBot", (), {"send_message": AsyncMock()})()

    monkeypatch.setattr(tg_bot, "db", database)
    monkeypatch.setattr(tg_bot, "bot_instance", fake_bot)
    monkeypatch.setattr(tg_bot.config, "TELEGRAM_CHAT_ID", "123456")

    try:
        assert await tg_bot.send_pending_cards() == 1
        assert await tg_bot.send_pending_cards() == 0
        assert fake_bot.send_message.await_count == 1
        assert database.get_vacancy_by_id(vacancy["id"])["status"] == "sent"
    finally:
        database.close()


@pytest.mark.asyncio
async def test_send_pending_cards_releases_claim_after_telegram_failure(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from modules.database import Database

    database = Database(tmp_path / "telegram-failure.sqlite")
    database.init()
    vacancy = {
        "id": "telegram-delivery-retry",
        "source": "hh",
        "title": "Synthetic SRE",
        "employer": "Synthetic Corp",
        "url": "https://hh.ru/vacancy/456",
        "score": 8,
    }
    assert database.add_vacancy(vacancy) is True
    fake_bot = type(
        "FakeBot",
        (),
        {"send_message": AsyncMock(side_effect=[RuntimeError("synthetic Telegram outage"), None])},
    )()

    monkeypatch.setattr(tg_bot, "db", database)
    monkeypatch.setattr(tg_bot, "bot_instance", fake_bot)
    monkeypatch.setattr(tg_bot.config, "TELEGRAM_CHAT_ID", "123456")

    try:
        assert await tg_bot.send_pending_cards() == 0
        assert database.get_vacancy_by_id(vacancy["id"])["status"] == "new"
        assert await tg_bot.send_pending_cards() == 1
        assert fake_bot.send_message.await_count == 2
        assert database.get_vacancy_by_id(vacancy["id"])["status"] == "sent"
    finally:
        database.close()
