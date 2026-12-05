"""Telegram channel source adapter using an existing Telethon session."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

try:
    from telethon import TelegramClient
    TELETHON_AVAILABLE = True
except ImportError:
    TelegramClient = None
    TELETHON_AVAILABLE = False

from configs import config
from modules.security import mask_text
from modules.sources import BaseSource, Vacancy, register_source

log = logging.getLogger(__name__)


@register_source
class TelegramSource(BaseSource):
    """Read public channel messages through an already-authorized Telethon session."""

    SOURCE_KEY = "telegram"
    BASE_URL = "https://t.me"
    RATE_LIMIT = 0.5
    BURST = 1
    TIMEOUT = 30.0
    MAX_RETRIES = 2

    def __init__(
        self,
        *,
        channels: Optional[list[str]] = None,
        api_id: Optional[int] = None,
        api_hash: Optional[str] = None,
        session: Optional[str] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        configured_channels = config.TG_CHANNELS if channels is None else channels
        self.channels = [
            channel.strip().lstrip("@")
            for channel in configured_channels
            if isinstance(channel, str) and channel.strip()
        ]
        self.api_id = config.TELEGRAM_API_ID if api_id is None else api_id
        self.api_hash = config.TELEGRAM_API_HASH if api_hash is None else api_hash
        self.session = session or config.TELEGRAM_SESSION_PATH

    async def fetch_vacancies(
        self,
        query: str,
        page: int = 0,
        per_page: int = 50,
        **extra_params,
    ) -> list[Vacancy]:
        """Fetch recent channel messages without prompting for interactive login."""
        wanted = [
            channel.strip().lstrip("@")
            for channel in (query or ",".join(self.channels)).split(",")
            if channel.strip()
        ]
        if not wanted:
            return []
        if not TELETHON_AVAILABLE:
            log.warning("Telegram source unavailable: Telethon is not installed")
            return []
        if not self.api_id or not self.api_hash:
            log.warning("Telegram source unavailable: API credentials are incomplete")
            return []

        session_path = Path(self.session).expanduser()
        session_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        session_file = (
            session_path
            if session_path.suffix == ".session"
            else Path(f"{session_path}.session")
        )
        try:
            file_descriptor = os.open(
                session_file,
                os.O_CREAT | os.O_EXCL | os.O_RDWR,
                0o600,
            )
        except FileExistsError:
            if os.name == "posix":
                os.chmod(session_file, 0o600)
        else:
            os.close(file_descriptor)
        client = TelegramClient(str(session_file), self.api_id, self.api_hash)
        vacancies: list[Vacancy] = []
        try:
            await client.connect()
            if not await client.is_user_authorized():
                log.warning(
                    "Telegram source skipped: session is not authorized; "
                    "complete session setup outside the harvest process"
                )
                return []

            for channel in wanted:
                try:
                    entity = await client.get_entity(channel)
                    title = getattr(entity, "title", None) or channel
                    async for message in client.iter_messages(
                        entity,
                        limit=min(max(1, per_page), 100),
                    ):
                        message_text = (message.message or "").strip()
                        if not message_text:
                            continue
                        message_id = getattr(message, "id", 0) or 0
                        vacancies.append(
                            Vacancy(
                                id=f"tg_{channel}_{message_id}",
                                source="telegram",
                                title=message_text.splitlines()[0][:120],
                                employer=str(title),
                                url=f"https://t.me/{channel}/{message_id}",
                                description=message_text,
                                remote=True,
                            )
                        )
                except Exception as exc:
                    log.warning(
                        "Failed to read Telegram channel %s: %s",
                        channel,
                        mask_text(str(exc)),
                    )
        finally:
            try:
                await client.disconnect()
            except Exception as exc:
                log.warning("Telegram session disconnect failed: %s", mask_text(str(exc)))
        return vacancies
