"""The route engine is checked against an independent exhaustive search."""

import heapq
import random
from datetime import date, datetime
from io import BytesIO
from zipfile import ZipFile

import pytest

from backend.app.service.raptor import Network
from backend.app.sources.mta.timetable import (
    NEW_YORK,
    DatedTrip,
    parse_timetable,
    platform_transfers,
    service_day_start,
)


def random_case(seed):
    rng = random.Random(seed)
    stops = [f"s{i}" for i in range(9)]
    trips = []
    for line in range(6):
        path = rng.sample(stops, rng.randint(3, 6))
        for index in range(rng.randint(2, 6)):
            clock = rng.randint(0, 120)
            arrivals, departures = [], []
            for _ in path:
                arrivals.append(clock)
                clock += rng.randint(0, 2)
                departures.append(clock)
                clock += rng.randint(1, 15)
            trips.append(
                DatedTrip(
                    f"{line}-{index}", str(line), "", tuple(path),
                    tuple(arrivals), tuple(departures),
                )
            )
    transfers = {s: {s: 2} for s in stops}
    for _ in range(4):
        a, b = rng.sample(stops, 2)
        transfers[a][b] = rng.randint(3, 10)
    return trips, transfers, *rng.sample(stops, 2)


def earliest(trips, transfers, origin, target, when):
    """Time-expanded Dijkstra over single calls; shares no code with the engine."""
    heap, seen, count = [(when, 0, ("at", origin))], set(), 0
    while heap:
        time, _, state = heapq.heappop(heap)
        if state in seen:
            continue
        seen.add(state)
        if state[0] == "arrived" and state[1] == target:
            return time
        following = []
        if state[0] == "at":
            for t, trip in enumerate(trips):
                for i, stop in enumerate(trip.stops[:-1]):
                    if stop == state[1] and trip.departures[i] >= time:
                        following.append((trip.arrivals[i + 1], ("on", t, i + 1)))
        elif state[0] == "on":
            trip, i = trips[state[1]], state[2]
            following.append((time, ("arrived", trip.stops[i])))
            if i + 1 < len(trip.stops):
                following.append((trip.arrivals[i + 1], ("on", state[1], i + 1)))
        else:
            for stop, cost in transfers[state[1]].items():
                following.append((time + cost, ("at", stop)))
        for t, s in following:
            count += 1
            heapq.heappush(heap, (t, count, s))
    return None


def assert_valid(journey, transfers, origin, target):
    assert journey.legs[0].trip.stops[journey.legs[0].board] == origin
    assert journey.legs[-1].trip.stops[journey.legs[-1].alight] == target
    for leg in journey.legs:
        assert leg.board < leg.alight
    for a, b in zip(journey.legs, journey.legs[1:]):
        change = transfers[a.trip.stops[a.alight]][b.trip.stops[b.board]]
        assert a.trip.arrivals[a.alight] + change <= b.trip.departures[b.board]


@pytest.mark.parametrize("seed", range(200))
def test_engine_matches_exhaustive_search(seed):
    trips, transfers, origin, target = random_case(seed)
    network = Network(trips)
    expected = earliest(trips, transfers, origin, target, 20)
    found = network.depart({origin: 0}, {target: 0}, transfers, 20, max_trains=20)
    assert (found[-1].arrival if found else None) == expected
    for journey in found:
        assert_valid(journey, transfers, origin, target)
    # Each extra train must pay for itself.
    assert [len(j.legs) for j in found] == sorted({len(j.legs) for j in found})
    if expected is None:
        return
    # The latest departure for that arrival must reproduce it, and leave no later.
    late = network.arrive({origin: 0}, {target: 0}, transfers, expected, max_trains=20)
    journey = late[-1]
    assert_valid(journey, transfers, origin, target)
    assert journey.departure >= 20 and journey.arrival <= expected
    assert earliest(trips, transfers, origin, target, journey.departure) <= expected
    after = earliest(trips, transfers, origin, target, journey.departure + 1)
    assert after is None or after > expected


def trip(name, route, calls):
    stops, times = zip(*calls)
    return DatedTrip(name, route, "", stops, times, times)


def test_avoid_and_only_filter_canonical_lines():
    trips = [
        trip("a", "7X", [("A", 10), ("B", 20)]),
        trip("b", "F", [("A", 10), ("B", 30)]),
    ]
    network, transfers = Network(trips), {}
    search = lambda **k: network.depart({"A": 0}, {"B": 0}, transfers, 0, **k)
    assert search()[-1].routes == ("7",)
    assert search(avoid=frozenset({"7"}))[-1].routes == ("F",)
    assert search(only=frozenset({"F"}))[-1].arrival == 30
    assert search(avoid=frozenset({"7", "F"})) == []


def test_access_and_egress_walks_are_counted():
    network = Network([trip("a", "1", [("A", 100), ("B", 200)])])
    journey = network.depart({"A": 50}, {"B": 30}, {}, 0)[0]
    assert (journey.departure, journey.arrival) == (0, 230)
    assert network.depart({"A": 101}, {"B": 0}, {}, 0) == []
    journey = network.arrive({"A": 50}, {"B": 30}, {}, 230)[0]
    assert (journey.departure, journey.arrival) == (50, 230)


def archive(**tables):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        for name, text in tables.items():
            output.writestr(f"{name}.txt", text)
    return buffer.getvalue()


def test_timetable_uses_service_dates_and_after_midnight_trips():
    timetable = parse_timetable(
        archive(
            calendar="service_id,monday,tuesday,wednesday,thursday,friday,saturday,"
            "sunday,start_date,end_date\nW,1,1,1,1,1,0,0,20261101,20270515\n",
            calendar_dates="service_id,date,exception_type\nW,20261126,2\n",
            trips="route_id,trip_id,service_id,trip_headsign\nA,t1,W,End\n",
            stop_times="trip_id,stop_id,arrival_time,departure_time,stop_sequence\n"
            "t1,A1N,24:30:00,24:30:00,1\nt1,A2N,24:40:00,24:41:00,2\n",
        )
    )
    # Monday's 24:30 trip runs on Tuesday at 00:30.
    start = int(datetime(2026, 12, 1, 0, 0, tzinfo=NEW_YORK).timestamp())
    found = timetable.trips_between(start, start + 3600)
    assert [datetime.fromtimestamp(t.departures[0], NEW_YORK).hour for t in found] == [0]
    # Thanksgiving has no weekday service, so nothing runs early on the Friday.
    friday = int(datetime(2026, 11, 27, 0, 0, tzinfo=NEW_YORK).timestamp())
    assert timetable.trips_between(friday, friday + 3600) == []


def test_service_day_starts_twelve_hours_before_noon_on_clock_changes():
    noon = datetime(2027, 3, 14, 12, tzinfo=NEW_YORK)
    assert service_day_start(date(2027, 3, 14)) == int(noon.timestamp()) - 43200


def test_platform_transfers_fill_gaps_and_keep_same_platform_changes_short():
    result = platform_transfers(
        {"x": ["R27", "142"], "y": ["A12"]},
        {("142", "142"): 180, ("A12", "A12"): 0, ("A12", "gone"): 5},
    )
    assert result["142N"]["142N"] == 60 and result["142N"]["142S"] == 180
    assert result["R27N"]["142S"] == 180
    assert result["A12N"]["A12S"] == 60
    assert "goneN" not in result["A12N"]
