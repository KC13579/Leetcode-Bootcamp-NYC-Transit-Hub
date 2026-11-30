import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from backend.app.models.itinerary import ElevatorDependency
from backend.app.repository.ElevatorRepository import Elevator, ElevatorRepository
from backend.app.repository.StationRepository import StationRepository
from backend.app.repository.TimetableRepository import TimetableRepository
from backend.app.service.directions import BOUND, directions_in

Role = Literal["enter", "transfer", "exit"]
BOTH = re.compile(r"both direction", re.I)
# Line lists such as "B/D/F/M platform" or "A/C/E service".
NAMED_LINES = re.compile(r"\b([A-Z0-9](?:/[A-Z0-9])*)\s+(?:platform|service|train)")
# Elevators for one platform that also lead to the others.
WHOLE_STATION = re.compile(r"rest of|all lines|fulton st complex|entire", re.I)
# Planned outages further away than this are not worth a warning for the trip.
PLANNED_NOTICE = timedelta(hours=24)


@dataclass(frozen=True)
class Need:
    """An elevator a platform depends on, and whether MTA's text settles that."""

    elevator: Elevator
    certain: bool


class StepFree:
    """A snapshot of which platforms can be reached without stairs at a moment."""

    def __init__(
        self,
        stations: StationRepository,
        elevators: list[Elevator],
        availability: dict[str, float],
        headsigns: dict[str, set[str]],
        when: datetime,
    ):
        """Index elevators by GTFS stop for one travel time."""
        self.stations = stations
        self.availability = availability
        self.headsigns = headsigns
        self.when = when
        self._by_stop: dict[str, list[Elevator]] = {}
        self._needs: dict[tuple[str, bool], list[Need]] = {}
        for elevator in elevators:
            for stop in elevator.stop_ids:
                self._by_stop.setdefault(stop, []).append(elevator)

    def needs(self, platform: str, transfer: bool = False) -> list[Need]:
        """List elevators that serve a platform and its direction.

        Changing trains inside a station does not use elevators that start at the street.
        """
        key = (platform, transfer)
        if key in self._needs:
            return self._needs[key]
        row = self.stations.platform(platform)
        result: list[Need] = []
        for elevator in self._by_stop.get(platform[:-1], ()) if row else ():
            shared = bool(WHOLE_STATION.search(elevator.text))
            if not elevator.lines & set(row.routes) and not shared:
                continue
            if transfer and elevator.from_street:
                continue
            certain = self._serves(elevator, platform)
            if certain is not None:
                result.append(Need(elevator, certain))
        self._needs[key] = result
        return result

    def _serves(self, elevator: Elevator, platform: str) -> bool | None:
        """Read MTA's text: True serves this platform, False is unclear, None does not."""
        row = self.stations.platform(platform)
        text = elevator.text
        stop, side = platform[:-1], platform[-1]
        directions = directions_in(
            text,
            {row.north_direction_label, *self.headsigns.get(f"{stop}N", ())},
            {row.south_direction_label, *self.headsigns.get(f"{stop}S", ())},
        )
        both = bool(BOTH.search(text))
        named = {line for match in NAMED_LINES.findall(text) for line in match.split("/")}
        # A direction may describe other lines' platforms on the way to this one.
        elsewhere = bool(WHOLE_STATION.search(text)) or (
            bool(named) and not named & set(row.routes)
        )
        if directions and side not in directions:
            return False if both or elsewhere else None
        if not elevator.lines & set(row.routes):
            return False
        if not directions and BOUND.search(text) and not both:
            return False
        # An elevator described only with other lines may still be on the way.
        return not named or bool(named & set(row.routes))

    def usable(self, platform: str, transfer: bool = False) -> bool:
        """Tell whether a platform is accessible with no blocking elevator outage."""
        row = self.stations.platform(platform)
        if row is None:
            return False
        if not (row.ada_north if platform[-1] == "N" else row.ada_south):
            return False
        needs = self.needs(platform, transfer)
        single = [need for need in needs if not need.elevator.redundant]
        backed_up = [need for need in needs if need.elevator.redundant]
        if any(self._is_out(need.elevator) for need in single):
            return False
        # Backups help only while at least one of them works.
        return not backed_up or not all(self._is_out(n.elevator) for n in backed_up)

    def _is_out(self, elevator: Elevator) -> bool:
        """Tell whether an elevator is, or is planned to be, out at the travel time."""
        return any(self._covers(outage) for outage in elevator.outages)

    def _covers(self, outage) -> bool:
        """Tell whether an outage includes the travel time."""
        if outage.start is not None and outage.start > self.when:
            return False
        if not outage.planned and self.when <= datetime.now(UTC):
            # Reported now: an optimistic return estimate does not end it.
            return True
        return outage.restore is None or outage.restore > self.when

    def describe(self, platform: str, role: Role) -> list[ElevatorDependency]:
        """Describe every elevator a rider relies on at a platform."""
        row = self.stations.platform(platform)
        result = []
        for need in self.needs(platform, role == "transfer"):
            elevator = need.elevator
            # Current outages matter to riders even when a return is estimated earlier.
            current = [
                o
                for o in elevator.outages
                if self._covers(o)
                or (not o.planned and (o.start is None or o.start <= datetime.now(UTC)))
            ]
            planned = [
                o
                for o in elevator.outages
                if o.planned
                and o.start is not None
                and self.when < o.start <= self.when + PLANNED_NOTICE
            ]
            status = (
                "out_of_service"
                if current
                else "planned_outage" if planned else "no_reported_outage"
            )
            result.append(
                ElevatorDependency(
                    equipment_id=elevator.equipment_id,
                    station_id=self.stations.resolve_stop_id(platform) or "",
                    station_name=row.name if row else "",
                    role=role,
                    serving=elevator.serving or None,
                    redundant=elevator.redundant,
                    certain=need.certain,
                    status=status,
                    expected_restore_at=current[0].restore if current else None,
                    alternative_route=elevator.alternative_route,
                    availability=self.availability.get(elevator.equipment_id),
                )
            )
        return result


class ElevatorService:
    def __init__(
        self,
        repository: ElevatorRepository,
        stations: StationRepository,
        timetables: TimetableRepository,
    ):
        """Store the dependencies and initialize the state required by this component."""
        self.repository = repository
        self.timetables = timetables
        self.stations = stations

    async def step_free(self, when: datetime) -> StepFree:
        """Prepare step-free information for one travel time."""
        await self.stations.ensure_loaded()
        elevators = await self.repository.elevators()
        return StepFree(
            self.stations,
            elevators,
            self.repository.availability(),
            await self.timetables.headsigns(),
            when,
        )
