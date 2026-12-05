"""hh.ru source adapter."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Optional

import config
from modules.sources import BaseSource, RateLimitError, Vacancy, register_source

log = logging.getLogger(__name__)


@register_source
class HHSource(BaseSource):
    """hh.ru vacancies via public API."""

    SOURCE_KEY = "hh"
    BASE_URL = "https://api.hh.ru"
    DEFAULT_HEADERS = {
        "User-Agent": "JobHunter/1.0 (job-hunter-bot)",
    }
    RATE_LIMIT = 0.5      # 1 request per 2 seconds (hh.ru is strict)
    BURST = 1
    TIMEOUT = 30.0
    MAX_RETRIES = 3

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._access_token = config.HH_ACCESS_TOKEN
        self._token_expires_at = config.HH_TOKEN_EXPIRES_AT

    async def _auth_headers(self, force_refresh: bool = False) -> dict | None:
        """Return a valid HH bearer token, refreshing through client credentials if needed."""
        if not force_refresh and self._access_token and (
            not self._token_expires_at or time.time() < self._token_expires_at - 60
        ):
            return {"Authorization": f"Bearer {self._access_token}"}

        if not (config.HH_CLIENT_ID and config.HH_CLIENT_SECRET):
            log.warning("hh.ru source skipped: valid HH_ACCESS_TOKEN or OAuth client credentials are required")
            return None

        response = await self._client.post(
            "https://hh.ru/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": config.HH_CLIENT_ID,
                "client_secret": config.HH_CLIENT_SECRET,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        self._access_token = payload.get("access_token", "")
        self._token_expires_at = time.time() + int(payload.get("expires_in", 3600))
        if not self._access_token:
            raise RuntimeError("hh.ru OAuth response did not contain access_token")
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
            "page": page,
            "per_page": min(per_page, 100),
            "area": extra_params.get("area", 113),  # Russia
        }
        # Optional filters
        if extra_params.get("experience"):
            params["experience"] = extra_params["experience"]
        if extra_params.get("schedule"):
            params["schedule"] = extra_params["schedule"]

        auth_headers = await self._auth_headers()
        if auth_headers is None:
            return []
        resp = await self._client.get(
            f"{self.BASE_URL}/vacancies", params=params, headers=auth_headers
        )
        if resp.status_code == 401 and config.HH_CLIENT_ID and config.HH_CLIENT_SECRET:
            auth_headers = await self._auth_headers(force_refresh=True)
            if auth_headers is not None:
                resp = await self._client.get(
                    f"{self.BASE_URL}/vacancies", params=params, headers=auth_headers
                )
        if resp.status_code == 429:
            raise RateLimitError("hh.ru rate limited")
        resp.raise_for_status()
        data = resp.json()

        vacancies = []
        for item in data.get("items", []):
            try:
                vac = self._parse_item(item)
                if vac:
                    vacancies.append(vac)
            except Exception as e:
                log.debug("Failed to parse hh item: %s", e)
        return vacancies

    def _parse_item(self, item: dict) -> Optional[Vacancy]:
        salary = item.get("salary") or {}
        return Vacancy(
            id=f"hh:{item['id']}",
            source="hh",
            title=item.get("name", ""),
            employer=(item.get("employer") or {}).get("name", ""),
            url=item.get("alternate_url", ""),
            description=(item.get("snippet") or {}).get("requirement", "") or "",
            salary_min=salary.get("from"),
            salary_max=salary.get("to"),
            currency=salary.get("currency", "RUB"),
            location=(item.get("area") or {}).get("name", ""),
            remote=item.get("work_format") in ("REMOTE", "HYBRID"),
            experience=(item.get("experience") or {}).get("name", ""),
            posted_at=self._parse_date(item.get("created_at")),
            raw=item,
        )

    @staticmethod
    def _parse_date(s: Optional[str]) -> Optional[datetime]:
        if not s:
            return None
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None