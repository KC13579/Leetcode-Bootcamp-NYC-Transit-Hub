from collections import defaultdict
from dataclasses import dataclass

from google.transit import gtfs_realtime_pb2

from backend.app.core.constants import canonical_route
from backend.app.sources.mta.realtime import FEEDS_BY_ROUTE
from backend.app.sources.mta.timetable import DatedTrip

MAX_FEED_AGE = 180
# A train this late to appear in the live feed is treated as not running.
MISSING_AFTER = 300


@dataclass(frozen=True)
class LiveTrip:
    trip_id: str
    route: str
    stops: tuple[str, ...]
    arrivals: tuple[int, ...]
    departures: tuple[int, ...]


def parse_live_trips(payload: bytes) -> tuple[int, list[LiveTrip]]:
    """Return a feed's publication time and its trips with their remaining calls."""
    message = gtfs_realtime_pb2.FeedMessage()
    message.ParseFromString(payload)
    trips = []
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        stops, arrivals, departures = [], [], []
        clock = 0
        for update in entity.trip_update.stop_time_update:
            arrival = update.arrival.time or update.departure.time
            departure = update.departure.time or update.arrival.time
            if not arrival or not update.stop_id or update.schedule_relationship == 1:
                continue
            # Predictions occasionally run backwards; a train cannot.
            clock = max(clock, arrival)
            arrivals.append(clock)
            clock = max(clock, departure)
            departures.append(clock)
            stops.append(update.stop_id)
        trip = entity.trip_update.trip
        trips.append(
            LiveTrip(
                trip.trip_id,
                trip.route_id,
                tuple(stops),
                tuple(arrivals),
                tuple(departures),
            )
        )
    return message.header.timestamp, trips


def covered_routes(fresh_feeds: set[str]) -> set[str]:
    """Return lines whose live feed is fresh enough to say which trains are running."""
    routes = {route for route, feed in FEEDS_BY_ROUTE.items() if feed in fresh_feeds}
    if {"nyct%2Fgtfs", "nyct%2Fgtfs-ace"} <= fresh_feeds:
        routes.add("S")
    return routes


def _live_key(value: str) -> str:
    """Normalize the dots that MTA writes inconsistently, mainly on Staten Island."""
    return value.replace("..", ".")


def apply_live(
    scheduled: list[DatedTrip], live: list[LiveTrip], covered: set[str], now: int
) -> list[DatedTrip]:
    """Replace scheduled times with predictions for trains that are or should be running."""
    by_key: dict[str, list[int]] = defaultdict(list)
    for index, trip in enumerate(scheduled):
        # A realtime ID is the scheduled ID after its prefix, sometimes cut short.
        key = _live_key(trip.trip_id.partition("_")[2])
        for length in {len(key), key.rfind("N") + 1, key.rfind("S") + 1}:
            if length > 0:
                by_key[key[:length]].append(index)
    used: set[int] = set()
    result: list[DatedTrip] = []
    for trip in live:
        match = next((i for i in by_key.get(_live_key(trip.trip_id), ()) if i not in used), None)
        headsign = ""
        if match is not None:
            used.add(match)
            headsign = scheduled[match].headsign
        if len(trip.stops) >= 2:
            result.append(
                DatedTrip(
                    trip.trip_id,
                    trip.route,
                    headsign,
                    trip.stops,
                    trip.arrivals,
                    trip.departures,
                    True,
                )
            )
    for index, trip in enumerate(scheduled):
        if index in used:
            continue
        if (
            canonical_route(trip.route) in covered
            and trip.departures[0] < now - MISSING_AFTER
        ):
            continue
        result.append(trip)
    return result
