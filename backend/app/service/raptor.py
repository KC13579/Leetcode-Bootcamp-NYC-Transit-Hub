"""RAPTOR public-transit search: earliest arrival for each number of trains."""

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property

from backend.app.core.constants import canonical_route
from backend.app.sources.mta.timetable import DatedTrip

Transfers = Mapping[str, Mapping[str, int]]


@dataclass(eq=False, slots=True)
class Line:
    """Trips with identical stops, ordered so that none overtakes another."""

    route: str
    stops: tuple[str, ...]
    trips: list[DatedTrip]
    # Times by stop position, then trip.
    arrivals: list[list[int]]
    departures: list[list[int]]


@dataclass(frozen=True, slots=True)
class Ride:
    """One train of a journey, linked to the rides before it."""

    previous: "Ride | None"
    line: Line
    trip: int
    board: int
    alight: int


@dataclass(frozen=True, slots=True)
class Leg:
    """One train of a finished journey in travel order."""

    trip: DatedTrip
    board: int
    alight: int


@dataclass(frozen=True, slots=True)
class Journey:
    """A complete itinerary between an access point and an egress point."""

    departure: int
    arrival: int
    legs: tuple[Leg, ...]

    @property
    def routes(self) -> tuple[str, ...]:
        """Return the line of each train, in travel order."""
        return tuple(canonical_route(leg.trip.route) for leg in self.legs)


class Network:
    """A searchable timetable for one time window."""

    def __init__(self, trips: Iterable[DatedTrip], *, _reverse: bool = False):
        """Group trips into lines; the reversed copy swaps direction and negates time."""
        self._trips = list(trips)
        self._is_reversed = _reverse
        self.lines: list[Line] = []
        self.lines_at: dict[str, list[tuple[int, int]]] = defaultdict(list)
        grouped: dict[tuple[str, tuple[str, ...]], list] = defaultdict(list)
        for trip in self._trips:
            if _reverse:
                stops = trip.stops[::-1]
                arrivals = tuple(-x for x in reversed(trip.departures))
                departures = tuple(-x for x in reversed(trip.arrivals))
            else:
                stops, arrivals, departures = (
                    trip.stops,
                    trip.arrivals,
                    trip.departures,
                )
            grouped[canonical_route(trip.route), stops].append(
                (departures, arrivals, trip)
            )
        for (route, stops), members in grouped.items():
            members.sort(key=lambda member: (member[0], member[1]))
            for chain in self._without_overtaking(members):
                index = len(self.lines)
                self.lines.append(
                    Line(
                        route,
                        stops,
                        [trip for _, _, trip in chain],
                        [list(column) for column in zip(*(m[1] for m in chain))],
                        [list(column) for column in zip(*(m[0] for m in chain))],
                    )
                )
                for position, stop in enumerate(stops):
                    self.lines_at[stop].append((index, position))

    @staticmethod
    def _without_overtaking(members: list) -> list[list]:
        """Split trips into chains in which a later trip is never earlier at any stop."""
        chains: list[list] = []
        for member in members:
            for chain in chains:
                last = chain[-1]
                if all(a <= b for a, b in zip(last[0], member[0])) and all(
                    a <= b for a, b in zip(last[1], member[1])
                ):
                    chain.append(member)
                    break
            else:
                chains.append([member])
        return chains

    @cached_property
    def reversed(self) -> "Network":
        """Return the time-reversed network used for arrive-by searches."""
        return Network(self._trips, _reverse=True)

    def depart(
        self,
        sources: Mapping[str, int],
        targets: Mapping[str, int],
        transfers: Transfers,
        when: int,
        avoid: frozenset[str] = frozenset(),
        only: frozenset[str] | None = None,
        max_trains: int = 5,
    ) -> list[Journey]:
        """Find the earliest arrivals when leaving at `when`, fewest trains first."""
        return [
            self._finish(time, ride, when)
            for time, ride in self._search(
                {stop: when + walk for stop, walk in sources.items()},
                targets,
                transfers,
                avoid,
                only,
                max_trains,
            )
        ]

    def arrive(
        self,
        sources: Mapping[str, int],
        targets: Mapping[str, int],
        transfers: Transfers,
        when: int,
        avoid: frozenset[str] = frozenset(),
        only: frozenset[str] | None = None,
        max_trains: int = 5,
    ) -> list[Journey]:
        """Find the latest departures that still arrive by `when`, fewest trains first."""
        backwards: dict[str, dict[str, int]] = defaultdict(dict)
        for origin, reachable in transfers.items():
            for stop, duration in reachable.items():
                backwards[stop][origin] = duration
        network = self.reversed
        return [
            network._finish_reversed(time, ride, targets)
            for time, ride in network._search(
                {stop: -when + walk for stop, walk in targets.items()},
                sources,
                backwards,
                avoid,
                only,
                max_trains,
            )
        ]

    def _search(
        self,
        ready: dict[str, int],
        targets: Mapping[str, int],
        transfers: Transfers,
        avoid: frozenset[str],
        only: frozenset[str] | None,
        max_trains: int,
    ) -> list[tuple[int, Ride]]:
        """Run RAPTOR rounds; each result reaches a target strictly earlier than the last."""
        infinity = float("inf")
        # Earliest time to board at a platform and the ride that got the rider there.
        labels: dict[str, tuple[int, Ride | None]] = {
            stop: (time, None) for stop, time in ready.items()
        }
        best_arrival: dict[str, int] = {}
        best_target: float = infinity
        marked = set(labels)
        results: list[tuple[int, Ride]] = []

        for _ in range(max_trains):
            # Each line is scanned once, from the first platform that improved.
            queue: dict[int, int] = {}
            for stop in marked:
                for index, position in self.lines_at.get(stop, ()):
                    if position < queue.get(index, 1 << 30):
                        queue[index] = position
            previous, labels = labels, dict(labels)
            improved: dict[str, tuple[int, Ride]] = {}
            round_best: tuple[float, Ride | None] = (best_target, None)

            for index, start in queue.items():
                line = self.lines[index]
                if line.route in avoid or (only is not None and line.route not in only):
                    continue
                trip, board = -1, -1
                source: Ride | None = None
                for position in range(start, len(line.stops)):
                    stop = line.stops[position]
                    if trip >= 0:
                        time = line.arrivals[position][trip]
                        if time < best_arrival.get(stop, infinity) and (
                            time < round_best[0]
                        ):
                            ride = Ride(source, line, trip, board, position)
                            best_arrival[stop] = time
                            improved[stop] = (time, ride)
                            walk = targets.get(stop)
                            if walk is not None and time + walk < round_best[0]:
                                round_best = (time + walk, ride)
                    label = previous.get(stop)
                    if label is None:
                        continue
                    departures = line.departures[position]
                    if trip < 0 or label[0] <= departures[trip]:
                        candidate = bisect_left(departures, label[0])
                        if candidate < len(departures) and (
                            trip < 0 or candidate < trip
                        ):
                            trip, board, source = candidate, position, label[1]

            marked = set()
            for stop, (time, ride) in improved.items():
                for target, duration in transfers.get(stop, {}).items():
                    boardable = time + duration
                    current = labels.get(target)
                    if current is None or boardable < current[0]:
                        labels[target] = (boardable, ride)
                        marked.add(target)
            if round_best[1] is not None:
                best_target = round_best[0]
                results.append((int(best_target), round_best[1]))
            if not marked:
                break
        return results

    @staticmethod
    def _chain(ride: Ride) -> list[Ride]:
        """List a journey's rides in search order."""
        rides: list[Ride] = []
        current: Ride | None = ride
        while current is not None:
            rides.append(current)
            current = current.previous
        return rides[::-1]

    def _finish(self, time: int, ride: Ride, when: int) -> Journey:
        """Convert a forward search result into a journey."""
        legs = tuple(
            Leg(r.line.trips[r.trip], r.board, r.alight) for r in self._chain(ride)
        )
        return Journey(when, time, legs)

    def _finish_reversed(
        self, time: int, ride: Ride, targets: Mapping[str, int]
    ) -> Journey:
        """Convert a time-reversed search result back into travel order."""
        legs = []
        for r in reversed(self._chain(ride)):
            last = len(r.line.stops) - 1
            legs.append(Leg(r.line.trips[r.trip], last - r.alight, last - r.board))
        final = legs[-1]
        arrival = final.trip.arrivals[final.alight]
        return Journey(
            -time, arrival + targets[final.trip.stops[final.alight]], tuple(legs)
        )
