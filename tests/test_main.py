"""Tests for application entry-point configuration boundaries."""
from __future__ import annotations

import pytest

import main


@pytest.mark.parametrize("value", ["", "   "])
def test_int_env_uses_default_for_empty_values(monkeypatch, value: str) -> None:
    monkeypatch.setenv("OPTIONAL_INT", value)

    assert main.config._int_env("OPTIONAL_INT", 0, minimum=0) == 0


@pytest.mark.parametrize("value", ["", "invalid", "0", "-15"])
def test_parse_interval_uses_safe_default_for_invalid_values(monkeypatch, value: str) -> None:
    monkeypatch.setattr(main.config, "HARVEST_INTERVAL", value)

    assert main._parse_interval() == 900


def test_parse_interval_preserves_positive_values(monkeypatch) -> None:
    monkeypatch.setattr(main.config, "HARVEST_INTERVAL", "120")

    assert main._parse_interval() == 120


def test_owner_chat_id_must_be_positive(monkeypatch) -> None:
    monkeypatch.setattr(main.config, "TELEGRAM_CHAT_ID", "-100123")

    with pytest.raises(SystemExit, match="positive private-chat ID"):
        main._validate_owner_chat_id()


def test_owner_chat_id_accepts_positive_private_id(monkeypatch) -> None:
    monkeypatch.setattr(main.config, "TELEGRAM_CHAT_ID", "123456")

    assert main._validate_owner_chat_id() == 123456
