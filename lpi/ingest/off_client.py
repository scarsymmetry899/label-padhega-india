"""Rate-limited, read-only Open Food Facts API v2/v3 client."""

from __future__ import annotations

import os
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import httpx
from dotenv import load_dotenv
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from lpi.ingest.cache import IngestCache

OFF_BASE_URL = "https://world.openfoodfacts.org"
DEFAULT_SEARCH_FIELDS = (
    "code,product_name,brands,categories_tags,countries_tags,nutriments,"
    "ingredients_text,additives_tags,allergens_tags,serving_size,"
    "image_nutrition_url,image_ingredients_url,image_front_url,last_modified_t"
)


class MissingContactEmailError(RuntimeError):
    """Raised when LPI_CONTACT_EMAIL is missing before calling the live OFF API."""


class RateLimiter:
    """Sliding-window rate limiter supporting injectable clock/sleep for testing."""

    def __init__(
        self,
        max_calls: int,
        period_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.max_calls = max_calls
        self.period_seconds = period_seconds
        self._clock = clock
        self._sleeper = sleeper
        self._timestamps: deque[float] = deque()

    def acquire(self) -> float:
        """Block until a call slot is available; returns seconds slept."""
        slept = 0.0
        while True:
            now = self._clock()
            while self._timestamps and (now - self._timestamps[0]) >= self.period_seconds:
                self._timestamps.popleft()
            if len(self._timestamps) < self.max_calls:
                self._timestamps.append(now)
                return slept
            wait_for = self.period_seconds - (now - self._timestamps[0])
            if wait_for > 0:
                self._sleeper(wait_for)
                slept += wait_for


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 500, 502, 503, 504)
    return isinstance(exc, (httpx.ConnectError, httpx.ReadTimeout))


class OFFClient:
    """Read-only Open Food Facts API client with caching, rate limits, and backoff."""

    def __init__(
        self,
        contact_email: str | None = None,
        cache: IngestCache | None = None,
        transport: httpx.BaseTransport | None = None,
        product_limiter: RateLimiter | None = None,
        search_limiter: RateLimiter | None = None,
    ) -> None:
        load_dotenv()
        email = (contact_email or os.getenv("LPI_CONTACT_EMAIL") or "").strip()
        if not email or "@" not in email:
            raise MissingContactEmailError(
                "LPI_CONTACT_EMAIL must be set in .env to call the live Open Food Facts API."
            )
        self.user_agent = f"LabelPadhegaIndia/0.1 ({email})"
        self.cache = cache or IngestCache()
        self.product_limiter = product_limiter or RateLimiter(max_calls=10, period_seconds=60.0)
        self.search_limiter = search_limiter or RateLimiter(max_calls=6, period_seconds=60.0)
        self._client = httpx.Client(
            base_url=OFF_BASE_URL,
            headers={"User-Agent": self.user_agent},
            timeout=20.0,
            transport=transport,
        )

    def close(self) -> None:
        """Close the HTTP client."""
        self._client.close()

    @retry(
        retry=retry_if_exception(_is_retryable_error),
        wait=wait_exponential_jitter(initial=1.0, max=20.0),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self._client.get(path, params=params)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object from {path}")
        return data

    def get_product(self, barcode: str) -> dict[str, Any] | None:
        """Fetch a single product from OFF v3 (cached per IST day, <= 10 req/min)."""
        cached = self.cache.get_product_today(barcode)
        if cached is not None:
            return cached
        self.product_limiter.acquire()
        payload = self._get_json(f"/api/v3/product/{barcode}.json")
        if payload.get("status") == "failure" or "product" not in payload:
            return None
        product = payload["product"]
        if not isinstance(product, dict):
            return None
        self.cache.set_product_today(barcode, product)
        return product

    def search_india(self, page: int = 1, page_size: int = 100) -> list[dict[str, Any]]:
        """Search Indian products on OFF v2 (cached per IST day, <= 6 req/min)."""
        query_key = f"india:p{page}:n{page_size}"
        cached = self.cache.get_search(query_key)
        if cached is None:
            self.search_limiter.acquire()
            cached = self._get_json(
                "/api/v2/search",
                params={
                    "countries_tags_en": "india",
                    "fields": DEFAULT_SEARCH_FIELDS,
                    "page": page,
                    "page_size": page_size,
                },
            )
            self.cache.set_search(query_key, cached)
        products = cached.get("products", [])
        return [p for p in products if isinstance(p, dict)]
