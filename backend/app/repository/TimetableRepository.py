import asyncio
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Literal
from zipfile import BadZipFile

import httpx
from google.protobuf.message import DecodeError

from backend.app.core.errors import APIError
from backend.app.repository.StationRepository import StationRepository
from backend.app.service.raptor import Network
from backend.app.sources.mta.client import MTAClient
from backend.app.sources.mta.live import (
    MAX_FEED_AGE,
    apply_live,
    covered_routes,
    parse_live_trips,
)
from backend.app.sources.mta.realtime import ALL_FEEDS
from backend.app.sources.mta.timetable import (
    NEW_YORK,
    GTFSTimetable,
    parse_timetable,
    platform_transfers,
)

Kind = Literal["regular", "supplemented"]
# MTA publishes planned work in the supplemented schedule for the next seven days.
SUPPLEMENT_DAYS = 7
REFRESH_SECONDS = {"regular": 6 * 3600, "supplemented": 3600}
WINDOW_STEP = 1800
MAX_NETWORKS = 64


class TimetableRepository:
    """Loads schedules and prepares searchable networks for time windows."""

    def __init__(self, client: MTAClient, stations: StationRepository):
        """Store the dependencies and initialize the state required by this component."""
        self.client = client
        self.stations = stations
        self._loaded: dict[str, GTFSTimetable] = {}
        self._expires: dict[str, float] = {}
        self._locks = {"regular": asyncio.Lock(), "supplemented": asyncio.Lock()}
        self._refreshing: set[asyncio.Task] = set()
        self._networks: OrderedDict[tuple, Network] = OrderedDict()
        self._transfers: tuple[int, dict[str, dict[str, int]]] | None = None
        self._headsigns: tuple[int, dict[str, set[str]]] | None = None
        self._live: dict[str, tuple[bytes, int, list]] = {}

    async def preload(self) -> None:
        """Warm both schedules; failures are reported by the first real request instead."""
        for kind in ("regular", "supplemented"):
            try:
                await self.timetable(kind)
            except (APIError, httpx.HTTPError):
                continue

    async def timetable(self, kind: Kind) -> GTFSTimetable:
        """Return a schedule, refreshing an old copy in the background."""
        current = self._loaded.get(kind)
        if current is not None:
            if time.monotonic() >= self._expires[kind]:
                # Avoid repeated refreshes while this one runs.
                self._expires[kind] = time.monotonic() + 300
                task = asyncio.create_task(self._refresh(kind))
                self._refreshing.add(task)
                task.add_done_callback(self._refreshing.discard)
            return current
        async with self._locks[kind]:
            if kind not in self._loaded:
                await self._load(kind)
            return self._loaded[kind]

    async def _refresh(self, kind: Kind) -> None:
        """Replace an old schedule, keeping it when the source is unavailable."""
        try:
            await self._load(kind)
        except (APIError, httpx.HTTPError):
            return

    async def _load(self, kind: Kind) -> None:
        """Download and parse one schedule off the event loop."""
        payload = await (
            self.client.get_static_gtfs()
            if kind == "regular"
            else self.client.get_supplemented_gtfs()
        )
        try:
            parsed = await asyncio.to_thread(parse_timetable, payload)
        except (BadZipFile, KeyError, ValueError) as exc:
            raise APIError(502, "MTA returned an invalid schedule.") from exc
        if not parsed.trips:
            raise APIError(502, "MTA returned a schedule without trips.")
        self._loaded[kind] = parsed
        self._expires[kind] = time.monotonic() + REFRESH_SECONDS[kind]
        for key in [key for key in self._networks if key[0] == kind]:
            del self._networks[key]

    async def has_planned_work(self, when: datetime) -> bool:
        """Tell whether the supplemented schedule is available and covers a moment."""
        today = datetime.now(NEW_YORK).date()
        day = when.astimezone(NEW_YORK).date()
        if not today <= day < today + timedelta(days=SUPPLEMENT_DAYS):
            return False
        try:
            await self.timetable("supplemented")
        except (APIError, httpx.HTTPError):
            return False
        return True

    async def network(self, kind: Kind, start: int, end: int) -> Network:
        """Return a searchable network for a window, rounded so nearby searches share it."""
        timetable = await self.timetable(kind)
        start -= start % WINDOW_STEP
        end += -end % WINDOW_STEP
        key = (kind, start, end)
        network = self._networks.get(key)
        if network is None:
            network = await asyncio.to_thread(
                lambda: Network(timetable.trips_between(start, end))
            )
            self._networks[key] = network
            while len(self._networks) > MAX_NETWORKS:
                self._networks.popitem(last=False)
        else:
            self._networks.move_to_end(key)
        return network

    async def live_network(self, kind: Kind, now: int, end: int) -> tuple[Network, bool]:
        """Return a network with live predictions and whether any feed was usable."""
        timetable = await self.timetable(kind)
        paths = sorted(ALL_FEEDS)
        payloads = await asyncio.gather(
            *(self.client.get_feed(path) for path in paths), return_exceptions=True
        )
        live, fresh = [], set()
        for path, payload in zip(paths, payloads):
            if not isinstance(payload, bytes):
                continue
            try:
                published, trips = self._parse_live(path, payload)
            except DecodeError:
                continue
            if abs(now - published) <= MAX_FEED_AGE:
                fresh.add(path)
                live.extend(trips)
        if not fresh:
            return await self.network(kind, now, end), False
        # A running train may have started long before the rider's window.
        scheduled = timetable.trips_between(now - 600, end)
        return Network(apply_live(scheduled, live, covered_routes(fresh), now)), True

    def _parse_live(self, path: str, payload: bytes) -> tuple[int, list]:
        """Decode a live feed once per download."""
        cached = self._live.get(path)
        if cached is None or cached[0] is not payload:
            cached = (payload, *parse_live_trips(payload))
            self._live[path] = cached
        return cached[1], cached[2]

    async def headsigns(self) -> dict[str, set[str]]:
        """Return the destinations of trains at each platform."""
        timetable = await self.timetable("regular")
        if self._headsigns is None or self._headsigns[0] != id(timetable):
            found: dict[str, set[str]] = {}
            seen = set()
            for trips in timetable.trips.values():
                for trip in trips:
                    if (trip.stops, trip.headsign) in seen:
                        continue
                    seen.add((trip.stops, trip.headsign))
                    for stop in trip.stops:
                        found.setdefault(stop, set()).add(trip.headsign)
            self._headsigns = (id(timetable), found)
        return self._headsigns[1]

    async def transfers(self) -> dict[str, dict[str, int]]:
        """Return platform-to-platform change times for the current schedule."""
        timetable = await self.timetable("regular")
        await self.stations.ensure_loaded()
        if self._transfers is None or self._transfers[0] != id(timetable):
            self._transfers = (
                id(timetable),
                platform_transfers(self.stations.complexes(), timetable.transfers),
            )
        return self._transfers[1]
