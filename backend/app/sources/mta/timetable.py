import csv
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from io import TextIOWrapper, BytesIO
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from backend.app.sources.mta.calendar import ServiceCalendar

NEW_YORK = ZoneInfo("America/New_York")
DEFAULT_CHANGE_SECONDS = 180
MIN_CHANGE_SECONDS = 60


@dataclass(frozen=True, slots=True)
class ScheduledTrip:
    """One trip; sequences are shared between the many trips that repeat them."""

    trip_id: str
    route: str
    headsign: str
    start: int
    stops: tuple[str, ...]
    arrivals: tuple[int, ...]
    departures: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class DatedTrip:
    """A trip on a real date with absolute epoch-second times."""

    trip_id: str
    route: str
    headsign: str
    stops: tuple[str, ...]
    arrivals: tuple[int, ...]
    departures: tuple[int, ...]
    live: bool = False


@dataclass
class GTFSTimetable:
    """Every scheduled trip of a static feed, indexed by service."""

    calendar: ServiceCalendar = field(default_factory=ServiceCalendar)
    trips: dict[str, list[ScheduledTrip]] = field(default_factory=dict)
    # Station-level transfer seconds, as published.
    transfers: dict[tuple[str, str], int] = field(default_factory=dict)

    def trips_between(self, start: int, end: int) -> list[DatedTrip]:
        """Return trips that run at any moment of an epoch-second window."""
        first = datetime.fromtimestamp(start, NEW_YORK).date() - timedelta(days=1)
        last = datetime.fromtimestamp(end, NEW_YORK).date()
        result = []
        day = first
        while day <= last:
            base = service_day_start(day)
            for service in sorted(self.calendar.services_on(day.strftime("%Y%m%d"))):
                for trip in self.trips.get(service, ()):
                    origin = base + trip.start
                    if origin > end or origin + trip.arrivals[-1] < start:
                        continue
                    result.append(
                        DatedTrip(
                            trip.trip_id,
                            trip.route,
                            trip.headsign,
                            trip.stops,
                            tuple(origin + x for x in trip.arrivals),
                            tuple(origin + x for x in trip.departures),
                        )
                    )
            day += timedelta(days=1)
        return result


def service_day_start(day: date) -> int:
    """Return the GTFS zero hour, noon minus twelve hours, which is stable on clock changes."""
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=NEW_YORK)
    return int(noon.timestamp()) - 12 * 3600


def seconds(clock: str) -> int:
    """Convert a GTFS HH:MM:SS clock, which may pass 24:00, into seconds."""
    hours, minutes, rest = clock.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(rest)


def parse_timetable(payload: bytes) -> GTFSTimetable:
    """Read a static GTFS archive into compact trips."""
    timetable = GTFSTimetable()
    with ZipFile(BytesIO(payload)) as archive:
        names = set(archive.namelist())

        def rows(name: str):
            """Yield the records of one optional GTFS table."""
            if name in names:
                with archive.open(name) as stream:
                    yield from csv.DictReader(
                        TextIOWrapper(stream, encoding="utf-8-sig", newline="")
                    )

        for row in rows("calendar.txt"):
            timetable.calendar.add_week(row)
        for row in rows("calendar_dates.txt"):
            timetable.calendar.add_exception(row)
        for row in rows("transfers.txt"):
            if row.get("transfer_type") != "3":
                timetable.transfers[row["from_stop_id"], row["to_stop_id"]] = int(
                    row.get("min_transfer_time") or DEFAULT_CHANGE_SECONDS
                )
        details = {
            row["trip_id"]: (
                sys.intern(row["route_id"]),
                sys.intern(row["service_id"]),
                sys.intern(row.get("trip_headsign") or ""),
            )
            for row in rows("trips.txt")
        }
        shared: dict[tuple, tuple] = {}

        def finish(trip_id: str, calls: list[tuple[int, str, int, int]]) -> None:
            """Store one completed trip using shared copies of its sequences."""
            if trip_id not in details or len(calls) < 2:
                return
            route, service, headsign = details[trip_id]
            calls.sort()
            start = calls[0][3]
            columns = (
                tuple(sys.intern(call[1]) for call in calls),
                tuple(call[2] - start for call in calls),
                tuple(call[3] - start for call in calls),
            )
            stops, arrivals, departures = (shared.setdefault(c, c) for c in columns)
            timetable.trips.setdefault(service, []).append(
                ScheduledTrip(
                    trip_id, route, headsign, start, stops, arrivals, departures
                )
            )

        # Both MTA archives list each trip's calls together, so one trip is held at a time.
        current, calls = None, []
        for row in rows("stop_times.txt"):
            if row["trip_id"] != current:
                if current is not None:
                    finish(current, calls)
                current, calls = row["trip_id"], []
            calls.append(
                (
                    int(row["stop_sequence"]),
                    row["stop_id"],
                    seconds(row["arrival_time"]),
                    seconds(row["departure_time"]),
                )
            )
        if current is not None:
            finish(current, calls)
    return timetable


def platform_transfers(
    stations: dict[str, list[str]], published: dict[tuple[str, str], int]
) -> dict[str, dict[str, int]]:
    """Expand station-level transfers to platforms, as {from: {to: seconds}}.

    `stations` maps each complex to its GTFS stations. Staying on one platform only
    needs the minimum change time; gaps inside a complex use the published default.
    """
    pairs = dict(published)
    for members in stations.values():
        for origin in members:
            for target in members:
                pairs.setdefault((origin, target), DEFAULT_CHANGE_SECONDS)
    known = {stop for members in stations.values() for stop in members}
    result: dict[str, dict[str, int]] = {}
    for (origin, target), duration in pairs.items():
        if origin not in known or target not in known:
            continue
        for a in (f"{origin}N", f"{origin}S"):
            for b in (f"{target}N", f"{target}S"):
                result.setdefault(a, {})[b] = (
                    MIN_CHANGE_SECONDS if a == b else max(MIN_CHANGE_SECONDS, duration)
                )
    return result
