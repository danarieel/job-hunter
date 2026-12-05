"""
Pluggable vacancy sources with rate limiting, retries, and circuit breaker.
Each source implements the Source protocol.
"""
from __future__ import annotations

import abc
import asyncio
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Vacancy:
    id: str
    source: str
    title: str
    employer: str
    url: str
    description: str = ""
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    currency: str = "RUB"
    location: str = ""
    remote: bool = False
    experience: str = ""
    skills: list[str] = field(default_factory=list)
    posted_at: Optional[datetime] = None
    raw: dict = field(default_factory=dict)

    def to_db_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "title": self.title,
            "employer": self.employer,
            "url": self.url,
            "description": self.description,
            "score": None,
            "verdict": None,
            "cover_letter": None,
        }


class RateLimiter:
    """Concurrency-safe token-bucket rate limiter with burst allowance."""

    def __init__(self, rate: float, burst: int = 1):
        try:
            rate_value = float(rate)
            burst_value = float(burst)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("rate and burst must be finite positive numbers") from exc
        if (
            isinstance(rate, bool)
            or not math.isfinite(rate_value)
            or rate_value <= 0
            or isinstance(burst, bool)
            or not math.isfinite(burst_value)
            or burst_value < 1
            or not burst_value.is_integer()
        ):
            raise ValueError("rate and burst must be finite positive numbers")
        self.rate = rate_value
        self.burst = int(burst_value)
        self._tokens = float(self.burst)
        self._last = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until one request token is available."""
        async with self._lock:
            now = time.monotonic()
            elapsed = max(0.0, now - self._last)
            self._tokens = min(self.burst, self._tokens + elapsed * self.rate)
            if self._tokens >= 1:
                self._tokens -= 1
                self._last = now
                return
            wait_time = (1 - self._tokens) / self.rate
            await asyncio.sleep(wait_time)
            self._tokens = 0.0
            self._last = time.monotonic()


class CircuitBreaker:
    """Circuit breaker with bounded half-open probes."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        half_open_max_calls: int = 1,
    ):
        try:
            recovery_value = float(recovery_timeout)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("invalid circuit breaker configuration") from exc
        if (
            isinstance(failure_threshold, bool)
            or not isinstance(failure_threshold, int)
            or failure_threshold < 1
            or not math.isfinite(recovery_value)
            or recovery_value <= 0
            or isinstance(half_open_max_calls, bool)
            or not isinstance(half_open_max_calls, int)
            or half_open_max_calls < 1
        ):
            raise ValueError("invalid circuit breaker configuration")
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_value
        self.half_open_max_calls = half_open_max_calls
        self._failures = 0
        self._last_failure: float | None = None
        self._state = "closed"
        self._half_open_calls = 0
        self._lock = asyncio.Lock()

    @property
    def state(self) -> str:
        """Return the observable state, including elapsed recovery windows."""
        if (
            self._state == "open"
            and self._last_failure is not None
            and time.monotonic() - self._last_failure >= self.recovery_timeout
        ):
            return "half-open"
        return self._state

    async def can_execute(self) -> bool:
        """Reserve a bounded probe slot when the recovery window has elapsed."""
        async with self._lock:
            if self._state == "closed":
                return True
            if self._state == "open":
                if self._last_failure is None:
                    return False
                if time.monotonic() - self._last_failure < self.recovery_timeout:
                    return False
                self._state = "half-open"
                self._half_open_calls = 0
            if self._half_open_calls >= self.half_open_max_calls:
                return False
            self._half_open_calls += 1
            return True

    async def record_success(self) -> None:
        """Close a recovering breaker after a successful probe."""
        async with self._lock:
            if self._state == "half-open":
                self._state = "closed"
                self._failures = 0
                self._last_failure = None
                self._half_open_calls = 0
                log.info("Circuit breaker CLOSED")
            elif self._state == "closed":
                self._failures = 0
                self._last_failure = None

    async def release_probe(self) -> None:
        """Release a half-open slot when a probe is cancelled before completion."""
        async with self._lock:
            if self._state == "half-open" and self._half_open_calls > 0:
                self._half_open_calls -= 1

    async def record_failure(self) -> None:
        """Open or reopen the breaker after a failed request/probe."""
        async with self._lock:
            now = time.monotonic()
            if self._state == "half-open":
                self._state = "open"
                self._last_failure = now
                self._half_open_calls = 0
                log.warning("Circuit breaker OPEN (half-open probe failed)")
                return
            if self._state == "open":
                self._last_failure = now
                return
            self._failures += 1
            self._last_failure = now
            if self._failures >= self.failure_threshold:
                self._state = "open"
                log.warning("Circuit breaker OPEN after %d failures", self._failures)


class BaseSource(abc.ABC):
    """Abstract base for all vacancy sources. Subclasses must implement `fetch_vacancies`."""

    SOURCE_KEY: str = "base"
    BASE_URL: str = ""
    DEFAULT_HEADERS: dict = {}
    RATE_LIMIT: float = 1.0
    BURST: int = 2
    TIMEOUT: float = 30.0
    MAX_RETRIES: int = 3

    def __init__(
        self,
        *,
        rate_limit: Optional[float] = None,
        burst: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        headers: Optional[dict] = None,
        proxy: Optional[str] = None,
    ):
        effective_rate = self.RATE_LIMIT if rate_limit is None else rate_limit
        effective_burst = self.BURST if burst is None else burst
        try:
            self.timeout = float(self.TIMEOUT if timeout is None else timeout)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("timeout must be a finite positive number") from exc
        self.max_retries = self.MAX_RETRIES if max_retries is None else max_retries
        if (
            not math.isfinite(self.timeout)
            or self.timeout <= 0
            or isinstance(self.max_retries, bool)
            or not isinstance(self.max_retries, int)
            or self.max_retries < 1
        ):
            raise ValueError("timeout and max_retries must be valid positive values")
        self.rate_limiter = RateLimiter(rate=effective_rate, burst=effective_burst)
        self.circuit = CircuitBreaker()
        self._headers = {**self.DEFAULT_HEADERS, **(headers or {})}
        self._proxy = proxy
        self._client: Optional[httpx.AsyncClient] = None
        self._stats = {
            "requests": 0,
            "success": 0,
            "errors": 0,
            "rate_limited": 0,
            "circuit_open": 0,
        }

    async def __aenter__(self) -> "BaseSource":
        if self._client is not None:
            await self._client.aclose()
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            proxy=self._proxy,
            headers=self._headers,
            follow_redirects=False,
        )
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def search(
        self,
        query: str,
        *,
        page: int = 0,
        per_page: int = 50,
        **extra_params,
    ) -> list[Vacancy]:
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        if not query.strip():
            return []
        if (
            isinstance(page, bool)
            or not isinstance(page, int)
            or page < 0
            or isinstance(per_page, bool)
            or not isinstance(per_page, int)
            or per_page < 1
        ):
            raise ValueError("page must be a non-negative integer and per_page must be positive")
        if not await self.circuit.can_execute():
            self._stats["circuit_open"] += 1
            raise CircuitOpenError(f"Circuit breaker open for {self.SOURCE_KEY}")

        try:
            await self.rate_limiter.acquire()
            vacancies = await self._fetch_with_retry(query, page, per_page, **extra_params)
            if not isinstance(vacancies, list):
                raise TypeError(f"{self.SOURCE_KEY} source returned a non-list result")
            self._stats["success"] += 1
            await self.circuit.record_success()
            return vacancies
        except asyncio.CancelledError:
            await self.circuit.release_probe()
            raise
        except RateLimitError:
            self._stats["rate_limited"] += 1
            await self.circuit.record_failure()
            raise
        except Exception:
            self._stats["errors"] += 1
            await self.circuit.record_failure()
            raise

    async def _fetch_with_retry(
        self,
        query: str,
        page: int,
        per_page: int,
        **extra,
    ) -> list[Vacancy]:
        @retry(
            wait=wait_exponential_jitter(initial=1, max=30),
            stop=stop_after_attempt(self.max_retries),
            retry=retry_if_exception(
                lambda exc: isinstance(exc, (httpx.RequestError, RateLimitError))
                or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and (
                        exc.response.status_code in {408, 425, 429}
                        or exc.response.status_code >= 500
                    )
                )
            ),
            before_sleep=lambda state: log.warning(
                "Retrying source %s (attempt %d)",
                self.SOURCE_KEY,
                state.attempt_number,
            ),
            reraise=True,
        )
        async def _do() -> list[Vacancy]:
            self._stats["requests"] += 1
            if not self._client:
                raise RuntimeError("Source not entered (use async with)")
            return await self.fetch_vacancies(query, page, per_page, **extra)
        return await _do()

    @abc.abstractmethod
    async def fetch_vacancies(
        self,
        query: str,
        page: int,
        per_page: int,
        **extra_params,
    ) -> list[Vacancy]:
        ...

    def get_stats(self) -> dict:
        return {**self._stats, "circuit_state": self.circuit.state}
class SourceError(Exception):
    pass


class RateLimitError(SourceError):
    pass


class CircuitOpenError(SourceError):
    pass


_SOURCE_REGISTRY: dict[str, type[BaseSource]] = {}


def register_source(cls: type[BaseSource]) -> type[BaseSource]:
    """Decorator to register a source class."""
    _SOURCE_REGISTRY[cls.SOURCE_KEY] = cls
    return cls


def get_source(key: str, **kwargs) -> BaseSource:
    """Instantiate a registered source by key."""
    if key not in _SOURCE_REGISTRY:
        raise ValueError(f"Unknown source: {key}. Available: {list(_SOURCE_REGISTRY)}")
    return _SOURCE_REGISTRY[key](**kwargs)


def list_sources() -> list[str]:
    """List registered source keys."""
    return list(_SOURCE_REGISTRY.keys())


def _auto_register_submodules() -> None:
    """Automatically import submodules of this package that define BaseSource subclasses."""
    import importlib
    import pkgutil

    import modules.sources as _pkg
    for _m in pkgutil.iter_modules(_pkg.__path__):
        if _m.name == "__init__":
            continue
        try:
            importlib.import_module(f"modules.sources.{_m.name}")
        except Exception as _e:
            log.debug("Failed to auto-import source module %s: %s", _m.name, _e)


_auto_register_submodules()
