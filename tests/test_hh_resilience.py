"""Regression tests for hh.ru response handling and retry policy."""
from __future__ import annotations

import httpx
import pytest
from tenacity import wait_none

import modules.sources as sources
from configs import config
from modules.sources import RateLimitError
from modules.sources.hh import HHSource


class _Response:
    def __init__(self, status_code: int, payload: object = None) -> None:
        self.status_code = status_code
        self.payload = payload
        self.request = httpx.Request("GET", "https://api.hh.ru/vacancies")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            response = httpx.Response(self.status_code, request=self.request)
            raise httpx.HTTPStatusError(
                "synthetic HTTP failure",
                request=self.request,
                response=response,
            )

    def json(self) -> object:
        return self.payload


class _Client:
    def __init__(self, responses: list[_Response]) -> None:
        self.responses = responses
        self.calls = 0

    async def get(self, *args, **kwargs) -> _Response:
        self.calls += 1
        return self.responses.pop(0)

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_hh_missing_items_are_safe(monkeypatch) -> None:
    monkeypatch.setattr(config, "HH_ACCESS_TOKEN", "")
    monkeypatch.setattr(config, "HH_CLIENT_ID", "")
    monkeypatch.setattr(config, "HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = _Client([_Response(200, {"unexpected": []})])

    assert await source.fetch_vacancies("DevOps") == []


@pytest.mark.asyncio
async def test_hh_rejects_malformed_response_envelope(monkeypatch) -> None:
    monkeypatch.setattr(config, "HH_ACCESS_TOKEN", "")
    monkeypatch.setattr(config, "HH_CLIENT_ID", "")
    monkeypatch.setattr(config, "HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = _Client([_Response(200, ["not", "an", "object"])])

    with pytest.raises(ValueError, match="invalid vacancies response"):
        await source.fetch_vacancies("DevOps")


@pytest.mark.asyncio
async def test_source_retries_transient_server_errors_only(monkeypatch) -> None:
    monkeypatch.setattr(sources, "wait_exponential_jitter", lambda **kwargs: wait_none())
    monkeypatch.setattr(config, "HH_ACCESS_TOKEN", "")
    monkeypatch.setattr(config, "HH_CLIENT_ID", "")
    monkeypatch.setattr(config, "HH_CLIENT_SECRET", "")
    source = HHSource(max_retries=2)
    fake_client = _Client([
        _Response(503),
        _Response(200, {"items": []}),
    ])
    async with source:
        source._client = fake_client
        assert await source.search("DevOps") == []
    assert fake_client.calls == 2

    not_found = HHSource(max_retries=3)
    missing_client = _Client([_Response(404)])
    async with not_found:
        not_found._client = missing_client
        with pytest.raises(httpx.HTTPStatusError):
            await not_found.search("DevOps")
    assert missing_client.calls == 1


@pytest.mark.asyncio
async def test_hh_rate_limit_is_explicit(monkeypatch) -> None:
    monkeypatch.setattr(config, "HH_ACCESS_TOKEN", "")
    monkeypatch.setattr(config, "HH_CLIENT_ID", "")
    monkeypatch.setattr(config, "HH_CLIENT_SECRET", "")
    source = HHSource()
    source._client = _Client([_Response(429)])

    with pytest.raises(RateLimitError):
        await source.fetch_vacancies("DevOps")
