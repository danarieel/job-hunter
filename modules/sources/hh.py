"""hh.ru source adapter with OAuth refresh and defensive response parsing."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Optional

import httpx

import config
from modules.sources import BaseSource, RateLimitError, Vacancy, register_source

log = logging.getLogger(__name__)


def _as_mapping(value: Any) -> dict:
    """Return a mapping value or an empty mapping for malformed API fields."""
    return value if isinstance(value, dict) else {}


def _as_int(value: Any) -> Optional[int]:
    """Convert API numeric values to integers without leaking malformed data."""
    if isinstance(value, bool):
        return None
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


@register_source
class HHSource(BaseSource):
    """hh.ru vacancies via REST API and optional OAuth client credentials."""

    SOURCE_KEY = "hh"
    BASE_URL = "https://api.hh.ru"
    DEFAULT_HEADERS = {"User-Agent": "JobHunter/1.0 (job-hunter-bot)"}
    RATE_LIMIT = 0.5
    BURST = 1
    TIMEOUT = 30.0
    MAX_RETRIES = 3

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._access_token = config.HH_ACCESS_TOKEN
        self._token_expires_at = config.HH_TOKEN_EXPIRES_AT

    async def _auth_headers(self, force_refresh: bool = False) -> dict[str, str]:
        """Return cached bearer credentials or refresh them using OAuth."""
        now = int(time.time())
        if (
            self._access_token
            and not force_refresh
            and (not self._token_expires_at or self._token_expires_at > now + 60)
        ):
            return {"Authorization": f"Bearer {self._access_token}"}

        if not (config.HH_CLIENT_ID and config.HH_CLIENT_SECRET):
            return (
                {"Authorization": f"Bearer {self._access_token}"}
                if self._access_token
                else {}
            )

        async with httpx.AsyncClient(timeout=20) as auth_client:
            response = await auth_client.post(
                "https://hh.ru/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": config.HH_CLIENT_ID,
                    "client_secret": config.HH_CLIENT_SECRET,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            response.raise_for_status()
            payload = response.json()

        if not isinstance(payload, dict):
            raise ValueError("hh.ru OAuth returned an invalid response")
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("hh.ru OAuth response does not contain an access token")
        try:
            expires_in = int(payload.get("expires_in", 3600))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("hh.ru OAuth returned an invalid token lifetime") from exc
        if expires_in <= 0:
            raise ValueError("hh.ru OAuth returned a non-positive token lifetime")

        self._access_token = access_token
        self._token_expires_at = now + expires_in
        return {"Authorization": f"Bearer {self._access_token}"}

    async def fetch_vacancies(
        self,
        query: str,
        page: int = 0,
        per_page: int = 50,
        **extra_params,
    ) -> list[Vacancy]:
        params = {
            "text": query,
            "page": max(0, page),
            "per_page": min(max(1, per_page), 100),
            "area": extra_params.get("area", 113),
        }
        if extra_params.get("experience"):
            params["experience"] = extra_params["experience"]
        if extra_params.get("schedule"):
            params["schedule"] = extra_params["schedule"]

        if self._client is None:
            raise RuntimeError("hh.ru source is not initialized")
        headers = await self._auth_headers()
        response = await self._client.get(
            f"{self.BASE_URL}/vacancies",
            params=params,
            headers=headers,
        )
        if response.status_code == 401 and config.HH_CLIENT_ID and config.HH_CLIENT_SECRET:
            headers = await self._auth_headers(force_refresh=True)
            response = await self._client.get(
                f"{self.BASE_URL}/vacancies",
                params=params,
                headers=headers,
            )
        if response.status_code == 429:
            raise RateLimitError("hh.ru rate limited")
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("hh.ru returned an invalid vacancies response")
        items = payload.get("items", [])
        if not isinstance(items, list):
            raise ValueError("hh.ru returned an invalid items collection")

        vacancies: list[Vacancy] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                vacancy = self._parse_item(item)
            except (KeyError, TypeError, ValueError) as exc:
                log.debug("Skipping malformed hh.ru vacancy: %s", type(exc).__name__)
                continue
            if vacancy is not None:
                vacancies.append(vacancy)
        return vacancies

    def _parse_item(self, item: dict) -> Optional[Vacancy]:
        """Parse one HH API vacancy while tolerating optional/malformed fields."""
        vacancy_id = item.get("id")
        if vacancy_id is None or not str(vacancy_id).strip():
            return None

        salary = _as_mapping(item.get("salary"))
        employer = _as_mapping(item.get("employer"))
        snippet = _as_mapping(item.get("snippet"))
        area = _as_mapping(item.get("area"))
        experience = _as_mapping(item.get("experience"))

        work_formats = item.get("work_format") or []
        if isinstance(work_formats, str):
            work_formats = [work_formats]
        if not isinstance(work_formats, list):
            work_formats = []
        format_names = {
            str(value.get("id") or value.get("name") or "").upper()
            if isinstance(value, dict)
            else str(value).upper()
            for value in work_formats
        }

        created_at = item.get("created_at")
        if not isinstance(created_at, str):
            created_at = None

        return Vacancy(
            id=f"hh:{vacancy_id}",
            source="hh",
            title=str(item.get("name") or ""),
            employer=str(employer.get("name") or ""),
            url=str(item.get("alternate_url") or ""),
            description=str(snippet.get("requirement") or snippet.get("responsibility") or ""),
            salary_min=_as_int(salary.get("from")),
            salary_max=_as_int(salary.get("to")),
            currency=str(salary.get("currency") or "RUB"),
            location=str(area.get("name") or ""),
            remote=bool(format_names & {"REMOTE", "HYBRID"}),
            experience=str(experience.get("name") or ""),
            posted_at=self._parse_date(created_at),
            raw=item,
        )

    @staticmethod
    def _parse_date(value: Optional[str]) -> Optional[datetime]:
        """Parse an ISO-8601 HH timestamp; return None for malformed values."""
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            return None
