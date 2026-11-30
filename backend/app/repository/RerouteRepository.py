import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from backend.app.core.constants import canonical_route
from backend.app.core.errors import APIError
from backend.app.sources.mta.client import MTAClient
from backend.app.sources.mta.realtime import feed_paths_for_routes
from backend.app.sources.mta.schedule import Schedule, direction_of, parse_schedule


@dataclass
class PatternEvidence:
    trip_id: str
    direction: str | None
    # Scheduled sequences this trip may follow, and whether they are its own or its line's.
    normal_patterns: set[tuple[str, ...]]
    basis: Literal["trip", "pattern", "none"]
    listed_stops: list[str]
    skipped_stops: list[str]
    canceled: bool
    updated_at: datetime | None


class RerouteRepository:
    def __init__(self, client: MTAClient):
        """Store the dependencies and initialize the state required by this component."""
        self.client = client
        self._schedule = Schedule()
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def find_patterns(
        self, route_id: str, direction: str | None
    ) -> list[PatternEvidence]:
        """Pair each running trip on a line with the schedule it can be compared to."""
        schedule = await self._load_schedule()
        today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d")
        result = []
        for path in sorted(feed_paths_for_routes([route_id])):
            payload = await self.client.get_feed(path)
            try:
                message = gtfs_realtime_pb2.FeedMessage()
                message.ParseFromString(payload)
            except DecodeError as exc:
                raise APIError(502, "MTA returned invalid trip-update data.") from exc
            updated = (
                datetime.fromtimestamp(message.header.timestamp, UTC)
                if message.header.timestamp
                else None
            )
            for entity in message.entity:
                if not entity.HasField("trip_update"):
                    continue
                update = entity.trip_update
                trip = update.trip
                if canonical_route(trip.route_id) != route_id:
                    continue
                listed = [
                    item.stop_id
                    for item in update.stop_time_update
                    if item.stop_id and item.schedule_relationship != 1
                ]
                skipped = [
                    item.stop_id
                    for item in update.stop_time_update
                    if item.stop_id and item.schedule_relationship == 1
                ]
                canceled = trip.schedule_relationship == 3
                if not (listed or skipped or canceled):
                    # The trip has finished; nothing remains to compare.
                    continue
                trip_direction = (
                    str(trip.direction_id)
                    if trip.HasField("direction_id")
                    else direction_of(listed + skipped)
                )
                if direction is not None and trip_direction != direction:
                    continue
                day = trip.start_date or today
                patterns = schedule.trip_candidates(trip.trip_id, day)
                basis: Literal["trip", "pattern", "none"] = "trip"
                if not patterns and trip_direction is not None:
                    patterns = schedule.line_patterns(route_id, trip_direction, day)
                    basis = "pattern"
                result.append(
                    PatternEvidence(
                        trip.trip_id,
                        trip_direction,
                        patterns,
                        basis if patterns else "none",
                        listed,
                        skipped,
                        canceled,
                        updated,
                    )
                )
        return result

    async def _load_schedule(self) -> Schedule:
        """Parse the static schedule off the event loop and cache it for six hours."""
        if time.monotonic() < self._expires_at:
            return self._schedule
        async with self._lock:
            if time.monotonic() < self._expires_at:
                return self._schedule
            payload = await self.client.get_static_gtfs()
            try:
                self._schedule = await asyncio.to_thread(parse_schedule, payload)
            except (BadZipFile, KeyError, ValueError) as exc:
                raise APIError(
                    502, "MTA returned invalid static stop-sequence data."
                ) from exc
            self._expires_at = time.monotonic() + 21600
            return self._schedule
