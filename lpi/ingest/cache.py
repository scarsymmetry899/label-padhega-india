"""Disk-backed response cache with daily deduplication for ingestion."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from diskcache import Cache

IST = timezone(timedelta(hours=5, minutes=30))


class IngestCache:
    """Wrapper around diskcache enforcing same-day product fetch deduplication."""

    def __init__(self, cache_dir: Path = Path("data/raw/cache")) -> None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache = Cache(str(cache_dir))

    @staticmethod
    def today_ist() -> str:
        """Return current IST date string (YYYY-MM-DD)."""
        return datetime.now(tz=IST).date().isoformat()

    @staticmethod
    def sha256_json(payload: Any) -> str:
        """Return deterministic SHA-256 hex digest for a JSON-serialisable object."""
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def get_product_today(self, barcode: str) -> dict[str, Any] | None:
        """Return cached product payload if already fetched today (IST)."""
        key = f"off:product:{barcode}"
        entry = self._cache.get(key)
        if isinstance(entry, dict) and entry.get("fetched_date") == self.today_ist():
            payload = entry.get("payload")
            if isinstance(payload, dict):
                return payload
        return None

    def set_product_today(self, barcode: str, payload: dict[str, Any]) -> None:
        """Store product payload tagged with today's IST date."""
        key = f"off:product:{barcode}"
        self._cache.set(key, {"fetched_date": self.today_ist(), "payload": payload})

    def get_search(self, query_key: str) -> dict[str, Any] | None:
        """Return cached search payload for the current IST date."""
        key = f"off:search:{self.today_ist()}:{query_key}"
        val = self._cache.get(key)
        return val if isinstance(val, dict) else None

    def set_search(self, query_key: str, payload: dict[str, Any]) -> None:
        """Store search payload tagged with today's IST date."""
        key = f"off:search:{self.today_ist()}:{query_key}"
        self._cache.set(key, payload)

    def close(self) -> None:
        """Close underlying diskcache handles."""
        self._cache.close()
