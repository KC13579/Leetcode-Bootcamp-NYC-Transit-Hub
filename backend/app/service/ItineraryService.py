import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from backend.app.core.constants import EXPRESS_ROUTES, canonical_route
from backend.app.core.errors import APIError
from backend.app.models.itinerary import (
    ElevatorDependency,
    Itinerary,
    ItineraryRequest,
    ItineraryResponse,
    ItinerarySegment,
)
from backend.app.models.planning import LocationInput
from backend.app.repository.StationRepository import StationRepository
from backend.app.repository.TimetableRepository import TimetableRepository
from backend.app.service.ElevatorService import ElevatorService, StepFree
from backend.app.service.PlaceService import PlaceService
from backend.app.service.raptor import Journey, Network

MAX_WALK_METERS = 1200
STREET_FACTOR = 1.3
WALK_METERS_PER_SECOND = 80 / 60
SEARCH_SECONDS = 4 * 3600
# An extra train must save this much to be worth the change.
TRAIN_WORTH_SECONDS = 180
MAX_OPTIONS = 4
LIVE_HORIZON = timedelta(hours=1)
NO_ROUTE = (
    "No subway route was found. Only the subway and Staten Island Railway are "
    "searched; the Staten Island Ferry and buses are not included."
)

NO_STEP_FREE = (
    "No step-free subway route was found. A station on the way may not be accessible "
    "in your direction, or an elevator it needs may be out."
)


@dataclass(frozen=True)
class Access:
    """How a rider reaches the subway: walking seconds to each platform."""

    walks: dict[str, int]
    name: str
    point: tuple[float, float] | None

    def only(self, allowed) -> "Access":
        """Keep the platforms that satisfy a condition."""
        walks = {stop: walk for stop, walk in self.walks.items() if allowed(stop)}
        return Access(walks, self.name, self.point)


def worthwhile(journeys: list[Journey], arriving: bool) -> list[Journey]:
    """Drop journeys whose extra trains save too little time."""
    kept: list[Journey] = []
    for journey in journeys:
        if kept:
            saved = (
                journey.departure - kept[-1].departure
                if arriving
                else kept[-1].arrival - journey.arrival
            )
            if saved < TRAIN_WORTH_SECONDS * (
                len(journey.legs) - len(kept[-1].legs)
            ):
                continue
        kept.append(journey)
    return kept


class ItineraryService:
    def __init__(
        self,
        timetables: TimetableRepository,
        stations: StationRepository,
        elevators: ElevatorService,
        places: PlaceService,
    ):
        """Store the dependencies and initialize the state required by this component."""
        self.timetables = timetables
        self.stations = stations
        self.elevators = elevators
        self.places = places

    async def preload(self) -> None:
        """Load schedules and elevator history so that the first trip is fast."""
        await asyncio.gather(
            self.timetables.preload(), self.elevators.repository.load_availability()
        )

    async def plan(self, request: ItineraryRequest) -> ItineraryResponse:
        """Plan subway itineraries with planned work, live trains and optional step-free access."""
        now = datetime.now(UTC)
        arriving = request.arrival_time is not None
        when = request.arrival_time or request.departure_time or now
        if not -timedelta(days=1) <= when - now <= timedelta(days=60):
            raise APIError(422, "Trips can be planned for the next 60 days.")
        origin = await self.resolve(request.origin)
        destination = await self.resolve(request.destination)
        if origin.walks == destination.walks:
            raise APIError(422, "Origin and destination must be different.")

        planned_work = await self.timetables.has_planned_work(when)
        kind = "supplemented" if planned_work else "regular"
        moment = int(when.timestamp())
        live = False
        soon = (
            timedelta(minutes=-5)
            <= when - now
            <= (timedelta(hours=2) if arriving else LIVE_HORIZON)
        )
        if soon:
            start = int(now.timestamp())
            network, live = await self.timetables.live_network(
                kind, start, max(moment, start) + SEARCH_SECONDS
            )
        elif arriving:
            network = await self.timetables.network(
                kind, moment - SEARCH_SECONDS, moment
            )
        else:
            network = await self.timetables.network(
                kind, moment, moment + SEARCH_SECONDS
            )
        transfers = await self.timetables.transfers()

        step_free = None
        if request.step_free:
            step_free = await self.elevators.step_free(when)
            origin, destination = (
                side.only(step_free.usable) for side in (origin, destination)
            )
            if not origin.walks or not destination.walks:
                side = "start" if not origin.walks else "destination"
                return ItineraryResponse(
                    itineraries=[],
                    includes_planned_work=planned_work,
                    includes_live_data=live,
                    note=f"No usable step-free platform was found at your {side}. "
                    "It may not be accessible, or an elevator it needs may be out.",
                )
            transfers = self.step_free_transfers(transfers, step_free)

        avoid = frozenset(canonical_route(route) for route in request.avoid_routes)
        note = None
        earliest = int(now.timestamp()) if soon else None

        def search(extra: frozenset[str] = frozenset()) -> list[Journey]:
            """Search once while avoiding some lines."""
            return self.find(
                network,
                origin,
                destination,
                transfers,
                moment,
                arriving,
                avoid | extra,
                earliest,
            )

        found = await asyncio.to_thread(search)
        if not found and arriving and soon:
            arriving = False
            moment = int(now.timestamp())
            found = await asyncio.to_thread(search)
            if found:
                note = "You can no longer arrive by then. These are the earliest trips."
        options = list(found)
        if found:
            best = found[-1]
            for route in dict.fromkeys(best.routes):
                options += await asyncio.to_thread(search, frozenset({route}))
        chosen = self._rank(options, arriving)
        return ItineraryResponse(
            itineraries=[
                self._describe(journey, origin, destination, transfers, step_free)
                for journey in chosen
            ],
            includes_planned_work=planned_work,
            includes_live_data=live,
            note=note if chosen else NO_STEP_FREE if step_free else NO_ROUTE,
        )

    async def resolve(self, location: LocationInput) -> Access:
        """Turn a station, place or point into walks to subway platforms."""
        await self.stations.ensure_loaded()
        if location.station_id:
            station = self.stations.get(location.station_id)
            if station is None:
                raise APIError(404, "Station not found")
            return Access(
                {f"{stop}{side}": 0 for stop in station.stop_ids for side in "NS"},
                station.name,
                None,
            )
        name = "Selected place"
        latitude, longitude = location.latitude, location.longitude
        if location.place_id:
            place = await self.places.get_place(location.place_id, None)
            name, latitude, longitude = place.name, place.latitude, place.longitude
        nearby = self.stations.within(latitude, longitude, MAX_WALK_METERS)
        if not nearby:
            raise APIError(422, "No subway station is within walking distance.")
        return Access(
            {
                f"{row.stop_id}{side}": math.ceil(
                    meters * STREET_FACTOR / WALK_METERS_PER_SECOND
                )
                for row, meters in nearby
                for side in "NS"
            },
            name,
            (latitude, longitude),
        )

    @staticmethod
    def find(
        network: Network,
        origin: Access,
        destination: Access,
        transfers: Mapping[str, Mapping[str, int]],
        when: int,
        arriving: bool,
        avoid: frozenset[str] = frozenset(),
        earliest: int | None = None,
        only: frozenset[str] | None = None,
    ) -> list[Journey]:
        """Return worthwhile journeys, fewest trains first, without needless early starts."""
        arguments = (origin.walks, destination.walks, transfers)
        if arriving:
            journeys = network.arrive(*arguments, when, avoid, only)
            if earliest is not None:
                journeys = [j for j in journeys if j.departure >= earliest]
            return worthwhile(journeys, True)
        result = []
        for journey in worthwhile(
            network.depart(*arguments, when, avoid, only), False
        ):
            # The same arrival may be possible with a later start.
            late = network.arrive(
                *arguments, journey.arrival, avoid, only, len(journey.legs)
            )
            result.append(late[-1] if late else journey)
        return result

    @staticmethod
    def step_free_transfers(
        transfers: Mapping[str, Mapping[str, int]], step_free: StepFree
    ) -> dict[str, dict[str, int]]:
        """Keep changes on one platform and between platforms usable without stairs."""
        return {
            origin: {
                target: duration
                for target, duration in reachable.items()
                if origin == target
                or (step_free.usable(origin, True) and step_free.usable(target, True))
            }
            for origin, reachable in transfers.items()
        }

    @staticmethod
    def _rank(journeys: list[Journey], arriving: bool) -> list[Journey]:
        """Keep the best journey for each line sequence and drop clearly slower ones."""
        if arriving:
            ordered = sorted(journeys, key=lambda j: (-j.departure, len(j.legs)))
        else:
            ordered = sorted(
                journeys, key=lambda j: (j.arrival, len(j.legs), -j.departure)
            )
        unique: dict[tuple[str, ...], Journey] = {}
        for journey in ordered:
            unique.setdefault(journey.routes, journey)
        chosen = list(unique.values())
        if not chosen:
            return []
        first = chosen[0]
        allowance = max(900, int(0.4 * (first.arrival - first.departure)))
        return [
            j
            for j in chosen
            if (
                first.departure - j.departure
                if arriving
                else j.arrival - first.arrival
            )
            <= allowance
        ][:MAX_OPTIONS]

    def _describe(
        self,
        journey: Journey,
        origin: Access,
        destination: Access,
        transfers: Mapping[str, Mapping[str, int]],
        step_free: StepFree | None,
    ) -> Itinerary:
        """Convert a journey into rider-facing segments."""
        segments: list[ItinerarySegment] = []
        legs = journey.legs
        first = legs[0].trip.stops[legs[0].board]
        walk = origin.walks[first]
        if walk:
            segments.append(
                self._walk(walk, origin.point, self._point(first), None, self._name(first))
            )
        for index, leg in enumerate(legs):
            trip = leg.trip
            stops = trip.stops[leg.board : leg.alight + 1]
            if index:
                before = legs[index - 1]
                left = before.trip.stops[before.alight]
                change = transfers[left][stops[0]]
                gap = trip.departures[leg.board] - before.trip.arrivals[before.alight]
                segments.append(
                    self._walk(
                        change,
                        self._point(left),
                        self._point(stops[0]),
                        self._name(left),
                        self._name(stops[0]),
                        max(0, gap - change),
                    )
                )
            segments.append(
                ItinerarySegment(
                    mode="subway",
                    duration_seconds=trip.arrivals[leg.alight]
                    - trip.departures[leg.board],
                    departure_time=_time(trip.departures[leg.board]),
                    arrival_time=_time(trip.arrivals[leg.alight]),
                    direction=trip.headsign or self._headsign(trip.stops[-1]),
                    boarding_stop_name=self._name(stops[0]),
                    alighting_stop_name=self._name(stops[-1]),
                    route_id=canonical_route(trip.route),
                    boarding_station_id=self.stations.resolve_stop_id(stops[0]),
                    alighting_station_id=self.stations.resolve_stop_id(stops[-1]),
                    station_ids=[
                        station
                        for stop in stops
                        if (station := self.stations.resolve_stop_id(stop))
                    ],
                    stop_names=[self._name(stop) for stop in stops],
                    path=[p for stop in stops if (p := self._point(stop))],
                    express=trip.route in EXPRESS_ROUTES,
                    live=trip.live,
                )
            )
        last = legs[-1].trip.stops[legs[-1].alight]
        walk = destination.walks[last]
        if walk:
            segments.append(
                self._walk(walk, self._point(last), destination.point, self._name(last), None)
            )
        elevators = self._elevators(journey, step_free) if step_free else None
        return Itinerary(
            duration_seconds=journey.arrival - journey.departure,
            transfer_count=len(legs) - 1,
            segments=segments,
            departure_time=_time(journey.departure),
            arrival_time=_time(journey.arrival),
            lines=list(journey.routes),
            live=any(leg.trip.live for leg in legs),
            elevators=elevators,
            single_points_of_failure=(
                len(
                    {e.equipment_id for e in elevators if e.certain and not e.redundant}
                )
                if elevators is not None
                else None
            ),
        )

    @staticmethod
    def _elevators(
        journey: Journey, step_free: StepFree
    ) -> list[ElevatorDependency]:
        """List the elevators used to enter, change trains and leave, once each."""
        legs = journey.legs
        uses = [(legs[0].trip.stops[legs[0].board], "enter")]
        for before, after in zip(legs, legs[1:]):
            left = before.trip.stops[before.alight]
            joined = after.trip.stops[after.board]
            if left != joined:
                uses += [(left, "transfer"), (joined, "transfer")]
        uses.append((legs[-1].trip.stops[legs[-1].alight], "exit"))
        found: dict[str, ElevatorDependency] = {}
        for platform, role in uses:
            for item in step_free.describe(platform, role):
                known = found.get(item.equipment_id)
                if known is None or (item.certain and not known.certain):
                    found[item.equipment_id] = item
        return list(found.values())

    @staticmethod
    def _walk(
        duration: int,
        start: tuple[float, float] | None,
        end: tuple[float, float] | None,
        start_name: str | None,
        end_name: str | None,
        wait: int = 0,
    ) -> ItinerarySegment:
        """Build a walking segment, including changes between trains."""
        return ItinerarySegment(
            mode="walking",
            duration_seconds=duration,
            boarding_stop_name=end_name,
            alighting_stop_name=start_name,
            path=[point for point in (start, end) if point],
            wait_seconds=wait,
        )

    def _name(self, stop: str) -> str:
        """Return the rider-facing name of a platform's station."""
        row = self.stations.platform(stop)
        return row.name if row else stop

    def _headsign(self, stop: str) -> str:
        """Name the last stop of a live train that has no published headsign."""
        return self._name(stop)

    def _point(self, stop: str) -> tuple[float, float] | None:
        """Return the coordinates of a platform's station."""
        row = self.stations.platform(stop)
        return (row.latitude, row.longitude) if row else None


def _time(value: int) -> datetime:
    """Convert epoch seconds into an aware UTC datetime."""
    return datetime.fromtimestamp(value, UTC)
