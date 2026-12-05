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

def test_owner_chat_authorization(monkeypatch) -> None:
    monkeypatch.setattr(tg_bot.config, "TELEGRAM_CHAT_ID", "123456")
    assert tg_bot._is_authorized_chat(123456) is True
    assert tg_bot._is_authorized_chat("123456") is True
    assert tg_bot._is_authorized_chat(-100123456) is False
    assert tg_bot._is_authorized_chat("0") is False
    assert tg_bot._is_authorized_chat("not-a-chat-id") is False
    assert tg_bot._is_authorized_chat(None) is False

def test_safe_url_rejects_non_http_schemes() -> None:
    assert tg_bot._safe_url("javascript:alert(1)") == "#"
    assert tg_bot._safe_url("data:text/html,test") == "#"
    assert tg_bot._safe_url("//example.com/path") == "#"
    assert tg_bot._safe_url("https://example.com/job") == "https://example.com/job"


def test_format_card_escapes_untrusted_link_target() -> None:
    card = {
        "id": "external-1",
        "source": "other",
        "title": "DevOps",
        "employer": "Example",
        "score": 8,
        "verdict": "Relevant",
        "cover_letter": "",
        "url": "javascript:alert(1)",
    }
    text = tg_bot._format_card(card)
    assert "href='#'" in text
    assert "javascript:" not in text

def test_format_card_preserves_hh_api_url_and_prefixed_id() -> None:
    card = {
        "id": "hh:12345",
        "source": "hh",
        "title": "DevOps",
        "employer": "Example",
        "score": 8,
        "verdict": "Relevant",
        "cover_letter": "",
        "url": "https://hh.ru/vacancy/12345?from=api",
    }
    text = tg_bot._format_card(card)
    assert "https://hh.ru/vacancy/12345?from=api" in text
    assert "hh:12345" not in text
