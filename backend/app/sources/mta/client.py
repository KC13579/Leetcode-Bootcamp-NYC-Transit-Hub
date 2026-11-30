import asyncio
import json
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from urllib.parse import urlencode

import httpx

from backend.app.config import Settings
from backend.app.core.errors import APIError


# How long an expired copy may stand in while the source is failing.
REALTIME_STALE_SECONDS = 120
STATIC_STALE_SECONDS = 24 * 60 * 60


@dataclass
class _CacheEntry:
    value: bytes
    expires_at: float
    fetched_at: datetime
    stale_until: float


class MTAClient:
    """Small async HTTP client with short-lived in-memory feed caching."""

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ):
        """Store the dependencies and initialize the state required by this component."""
        self.settings = settings
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(15),
            follow_redirects=True,
            transport=transport,
            headers={"User-Agent": "NYC-Transit-Hub-Class-Project/0.1"},
        )
        self._cache: dict[str, _CacheEntry] = {}
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def close(self) -> None:
        """Close the shared HTTP client and release its network resources."""
        await self._client.aclose()

    async def get_stations_csv(self) -> str:
        """Download cached MTA station metadata as Unicode CSV text."""
        data = await self._get(
            self.settings.mta_stations_url, 6 * 60 * 60, STATIC_STALE_SECONDS
        )
        return data.decode("utf-8-sig")

    def forget_stations_csv(self) -> None:
        """Drop a cached station list so a bad download is retried on the next request."""
        self._cache.pop(self.settings.mta_stations_url, None)

    async def get_static_gtfs(self) -> bytes:
        """Download and cache the MTA static GTFS ZIP archive."""
        return await self._get(
            self.settings.mta_static_gtfs_url,
            6 * 60 * 60,
            STATIC_STALE_SECONDS,
        )

    async def get_supplemented_gtfs(self) -> bytes:
        """Download the schedule that includes planned work for the next seven days."""
        return await self._get(
            self.settings.mta_supplemented_gtfs_url, 60 * 60, STATIC_STALE_SECONDS
        )

    async def get_elevator_history(self, since: str) -> list[dict]:
        """Download average monthly elevator availability since an ISO date."""
        query = urlencode(
            {
                "$select": (
                    "equipment_code,avg(_24_hour_availability) as availability,"
                    "count(*) as months"
                ),
                "$where": f"month >= '{since}T00:00:00' AND equipment_type='Elevator'",
                "$group": "equipment_code",
                "$limit": "5000",
            }
        )
        payload = await self._get(
            f"{self.settings.elevator_history_url}?{query}",
            24 * 60 * 60,
            STATIC_STALE_SECONDS,
        )
        return self._json_rows(payload, "MTA returned invalid elevator history.")

    async def get_feed(self, feed_path: str) -> bytes:
        """Download a short-lived cached MTA real-time feed."""
        url = f"{self.settings.mta_feed_base_url}/{feed_path}"
        return await self._get(url, 20, REALTIME_STALE_SECONDS)

    async def get_json_feed(self, feed_path: str, ttl_seconds: int = 20) -> list[dict]:
        """Download and validate an MTA equipment JSON feed."""
        payload = await self._get(
            f"{self.settings.mta_feed_base_url}/{feed_path}",
            ttl_seconds,
            REALTIME_STALE_SECONDS,
        )
        return self._json_rows(payload, "MTA returned invalid equipment data.")

    @staticmethod
    def _json_rows(payload: bytes, problem: str) -> list[dict]:
        """Decode a JSON array of objects or report unusable source data."""
        try:
            rows = json.loads(payload)
            if not isinstance(rows, list) or not all(
                isinstance(row, dict) for row in rows
            ):
                raise ValueError("Expected a JSON array of objects")
            return rows
        except (ValueError, TypeError) as exc:
            raise APIError(502, problem) from exc

    def feed_fetched_at(self, feed_path: str) -> datetime | None:
        """Return when a feed was really downloaded, even if a stale copy is being served."""
        entry = self._cache.get(f"{self.settings.mta_feed_base_url}/{feed_path}")
        return entry.fetched_at if entry else None

    async def _get(self, url: str, ttl_seconds: int, stale_seconds: int) -> bytes:
        """Retrieve cached bytes or download once per URL, tolerating brief source failures."""
        cached = self._cache.get(url)
        if cached and cached.expires_at > time.monotonic():
            return cached.value

        async with self._locks[url]:
            cached = self._cache.get(url)
            if cached and cached.expires_at > time.monotonic():
                return cached.value
            try:
                response = await self._client.get(url)
                response.raise_for_status()
            except httpx.HTTPError:
                if cached and cached.stale_until > time.monotonic():
                    return cached.value
                raise
            now = time.monotonic()
            self._cache[url] = _CacheEntry(
                response.content,
                now + ttl_seconds,
                datetime.now(UTC),
                now + ttl_seconds + stale_seconds,
            )
            return response.content
