"""Explicit Habr Career API source adapter."""
from __future__ import annotations

import logging
from typing import Any

import config
from modules.sources import BaseSource, RateLimitError, Vacancy, register_source

log = logging.getLogger(__name__)


@register_source
class HabrSource(BaseSource):
    """Habr Career adapter; requires an activated API application and token."""

    SOURCE_KEY = "habr"
    BASE_URL = config.HABR_API
    DEFAULT_HEADERS = {
        "User-Agent": "JobHunter/1.0 (job-hunter-bot)",
        **(
            {"Authorization": f"Bearer {config.HABR_API_TOKEN}"}
            if config.HABR_API_TOKEN
            else {}
        ),
    }
    RATE_LIMIT = 0.5
    BURST = 1
    TIMEOUT = 30.0
    MAX_RETRIES = 2

    async def fetch_vacancies(
        self,
        query: str,
        page: int = 0,
        per_page: int = 50,
        **extra_params,
    ) -> list[Vacancy]:
        if not self.BASE_URL or not config.HABR_API_TOKEN:
            raise RuntimeError("Habr Career requires HABR_API and HABR_API_TOKEN")
        if self._client is None:
            raise RuntimeError("Habr Career source is not initialized")

        params = {
            "text": query,
            "page": max(0, page),
            "per_page": min(max(1, per_page), 100),
        }
        if extra_params.get("area"):
            params["area"] = extra_params["area"]

        response = await self._client.get(f"{self.BASE_URL}/vacancies", params=params)
        if response.status_code == 429:
            raise RateLimitError("Habr Career rate limited")
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Habr Career returned an invalid response")
        items = payload.get("items", [])
        if not isinstance(items, list):
            raise ValueError("Habr Career returned an invalid items collection")

        vacancies: list[Vacancy] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            vacancy = self._parse_item(item)
            if vacancy is not None:
                vacancies.append(vacancy)
        return vacancies

    @staticmethod
    def _parse_item(item: dict[str, Any]) -> Vacancy | None:
        vacancy_id = item.get("id")
        if vacancy_id is None or not str(vacancy_id).strip():
            return None
        employer = item.get("employer")
        employer = employer if isinstance(employer, dict) else {}
        snippet = item.get("snippet")
        snippet = snippet if isinstance(snippet, dict) else {}
        return Vacancy(
            id=f"habr:{vacancy_id}",
            source="habr",
            title=str(item.get("name") or ""),
            employer=str(employer.get("name") or ""),
            url=str(item.get("alternate_url") or ""),
            description=str(snippet.get("requirement") or ""),
            raw=item,
        )
