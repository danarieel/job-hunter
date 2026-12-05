"""Habr careers source adapter."""
from __future__ import annotations

import logging

import config
from modules.sources import BaseSource, RateLimitError, Vacancy, register_source

log = logging.getLogger(__name__)


@register_source
class HabrSource(BaseSource):
    """habr.com vacancies via public API."""

    SOURCE_KEY = "habr"
    # habr.com careers API (env-overridable; default was previously a copy-paste
    # of the hh.ru API host, which is why the source kept failing)
    BASE_URL = config.HABR_API.rstrip("/")
    DEFAULT_HEADERS = {
        "User-Agent": "JobHunter/1.0 (job-hunter-bot)",
    }
    RATE_LIMIT = 0.5      # ~2 req/sec
    BURST = 2
    TIMEOUT = 30.0
    MAX_RETRIES = 3

    async def fetch_vacancies(
        self,
        query: str,
        page: int = 0,
        per_page: int = 50,
        **extra_params,
    ) -> list[Vacancy]:
        if not config.HABR_ACCESS_TOKEN or not config.HABR_API:
            log.info(
                "Habr Career source disabled: configure an activated OAuth app, "
                "HABR_ACCESS_TOKEN, and the API base URL from the official documentation"
            )
            return []

        params = {
            "text": query,
            "page": page,
            "per_page": min(per_page, 100),
        }
        if extra_params.get("area"):
            params["area"] = extra_params["area"]

        resp = await self._client.get(
            f"{self.BASE_URL}/vacancies",
            params=params,
            headers={"Authorization": f"Bearer {config.HABR_ACCESS_TOKEN}"},
        )
        if resp.status_code == 429:
            raise RateLimitError("habr rate limited")
        resp.raise_for_status()
        data = resp.json()

        vacancies = []
        for item in data.get("items", []):
            try:
                vac = self._parse_item(item)
                if vac:
                    vacancies.append(vac)
            except Exception as e:
                log.debug("Failed to parse habr item: %s", e)
        return vacancies

    def _parse_item(self, item: dict):
        salary = item.get("salary") or {}
        return Vacancy(
            id=f"habr:{item['id']}",
            source="habr",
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
            posted_at=None,
            raw=item,
        )
