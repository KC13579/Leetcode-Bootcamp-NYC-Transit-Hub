import csv
import sys
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO, TextIOWrapper
from zipfile import ZipFile

from backend.app.core.constants import canonical_route

Stops = tuple[str, ...]


@dataclass
class Schedule:
    """Published stop sequences, indexed for comparison with realtime trips."""

    by_trip_id: dict[str, Stops] = field(default_factory=dict)
    # Realtime-style keys ("000600_1..S03R") sorted for prefix search: (key, service, stops).
    by_realtime_key: list[tuple[str, str, Stops]] = field(default_factory=list)
    by_line: dict[tuple[str, str, str], set[Stops]] = field(default_factory=dict)
    weekly: dict[str, tuple[set[int], str, str]] = field(default_factory=dict)
    exceptions: dict[str, dict[str, str]] = field(default_factory=dict)

    def services_on(self, day: str) -> set[str]:
        """Return the service IDs running on a YYYYMMDD date, including holiday exceptions."""
        try:
            weekday = date(int(day[:4]), int(day[4:6]), int(day[6:8])).weekday()
        except ValueError:
            return set()
        active = {
            service
            for service, (days, start, end) in self.weekly.items()
            if weekday in days and start <= day <= end
        }
        for service, kind in self.exceptions.get(day, {}).items():
            if kind == "1":
                active.add(service)
            else:
                active.discard(service)
        return active

    def trip_candidates(self, trip_id: str, day: str) -> set[Stops]:
        """Find scheduled sequences for a realtime trip, whose ID may be a truncated key."""
        if trip_id in self.by_trip_id:
            return {self.by_trip_id[trip_id]}
        if "_" not in trip_id:
            return set()
        services = self.services_on(day)
        found: set[Stops] = set()
        index = bisect_left(self.by_realtime_key, (trip_id,))
        while index < len(self.by_realtime_key):
            key, service, stops = self.by_realtime_key[index]
            if not key.startswith(trip_id):
                break
            if service in services:
                found.add(stops)
            index += 1
        return found

    def line_patterns(self, route: str, direction: str, day: str) -> set[Stops]:
        """Return every stop sequence a line runs in one direction on a date."""
        patterns: set[Stops] = set()
        for service in self.services_on(day):
            patterns |= self.by_line.get((route, direction, service), set())
        return patterns


def direction_of(stops: list[str] | Stops) -> str | None:
    """Derive the GTFS direction from platform suffixes when they all agree."""
    suffixes = {stop[-1:] for stop in stops}
    return "0" if suffixes == {"N"} else "1" if suffixes == {"S"} else None


def parse_schedule(payload: bytes) -> Schedule:
    """Build the schedule index from the MTA static GTFS archive."""
    schedule = Schedule()
    with ZipFile(BytesIO(payload)) as archive:
        names = set(archive.namelist())

        def rows(name: str):
            """Yield the records of one optional GTFS table."""
            if name not in names:
                return
            with archive.open(name) as stream:
                yield from csv.DictReader(TextIOWrapper(stream, encoding="utf-8-sig"))

        grouped: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for row in rows("stop_times.txt"):
            grouped[row["trip_id"]].append(
                (int(row["stop_sequence"]), sys.intern(row["stop_id"]))
            )
        # Thousands of trips share a few hundred sequences; keep one copy of each.
        unique: dict[Stops, Stops] = {}
        for trip_id, stops in grouped.items():
            sequence = tuple(stop for _, stop in sorted(stops))
            schedule.by_trip_id[trip_id] = unique.setdefault(sequence, sequence)

        weekdays = (
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        )
        for row in rows("calendar.txt"):
            days = {i for i, name in enumerate(weekdays) if row[name] == "1"}
            schedule.weekly[row["service_id"]] = (
                days,
                row["start_date"],
                row["end_date"],
            )
        for row in rows("calendar_dates.txt"):
            schedule.exceptions.setdefault(row["date"], {})[row["service_id"]] = row[
                "exception_type"
            ]
        for row in rows("trips.txt"):
            sequence = schedule.by_trip_id.get(row["trip_id"])
            service = row.get("service_id")
            if not sequence or not service:
                continue
            key = row["trip_id"].partition("_")[2]
            if key:
                schedule.by_realtime_key.append((key, service, sequence))
            direction = direction_of(sequence)
            if direction is not None:
                line = (canonical_route(row["route_id"]), direction, service)
                schedule.by_line.setdefault(line, set()).add(sequence)
    schedule.by_realtime_key.sort()
    return schedule
