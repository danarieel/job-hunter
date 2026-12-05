"""Telegram channel source adapter (Telethon MTProto)."""
from __future__ import annotations

import logging
from typing import Optional

try:
    from telethon import TelegramClient
    from telethon.errors import FloodWaitError
    TELETHON_AVAILABLE = True
except Exception:
    TelegramClient = None
    FloodWaitError = Exception
    TELETHON_AVAILABLE = False

import config
from modules.sources import BaseSource, Vacancy, register_source

log = logging.getLogger(__name__)


@register_source
class TelegramSource(BaseSource):
    """Telegram channel vacancies via Telethon (requires API credentials)."""

    SOURCE_KEY = "telegram"
    BASE_URL = "https://t.me"
    RATE_LIMIT = 0.5      # ~2 req/sec
    BURST = 1
    TIMEOUT = 30.0
    MAX_RETRIES = 3

    def __init__(
        self,
        *,
        channels: Optional[list] = None,
        api_id: Optional[int] = None,
        api_hash: Optional[str] = None,
        phone: Optional[str] = None,
        session: Optional[str] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.channels = [
            c.strip().lstrip("@") for c in (channels or config.TG_CHANNELS) if (c or "").strip()
        ]
        self.api_id = api_id or config.TELEGRAM_API_ID
        self.api_hash = api_hash or config.TELEGRAM_API_HASH
        self.phone = phone or config.TELEGRAM_PHONE
        self.session = session or str(config.PROJECT_ROOT / ".tg_session")

    async def fetch_vacancies(
        self,
        query: str,
        page: int = 0,
        per_page: int = 50,
        **extra_params,
    ) -> list:
        wanted = [
            c.strip().lstrip("@")
            for c in (query or ",".join(self.channels or [])).split(",")
            if (c or "").strip()
        ]
        if not config.USE_TELEGRAM_CHANNELS:
            log.debug("Telegram source disabled by USE_TELEGRAM_CHANNELS=false")
            return []
        if not wanted:
            return []
        if not TELETHON_AVAILABLE:
            log.warning("Telegram source: telethon is not installed — cannot fetch channels")
            return []
        if not self.api_id or not self.api_hash:
            log.warning("Telegram source: TELEGRAM_API_ID/API_HASH are missing — cannot fetch channels")
            return []

        tg_client = TelegramClient(self.session, self.api_id, self.api_hash)
        out = []
        try:
            await tg_client.start(phone=lambda: self.phone)
            for ch in wanted:
                try:
                    entity = await tg_client.get_entity(ch)
                    title = getattr(entity, "title", None) or ch
                    async for msg in tg_client.iter_messages(entity, limit=per_page):
                        text = msg.message or ""
                        if not (text or "").strip():
                            continue
                        msg_id = getattr(msg, "id", 0) or 0
                        out.append(
                            Vacancy(
                                id=f"tg_{ch}_{msg_id}",
                                source="telegram",
                                title=(text.strip().split("\n")[0])[:120],
                                employer=title,
                                url=f"https://t.me/{ch}/{msg_id}",
                                description=text.strip(),
                                remote=True,
                            )
                        )
                except Exception as e:
                    log.warning("Failed to read Telegram channel %s: %s", ch, e)
        finally:
            try:
                await tg_client.disconnect()
            except Exception:
                pass
        return out
