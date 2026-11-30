"""Contracts for the route engine, step-free planning and the commute calendar."""

from datetime import date, datetime
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from backend.app.models.planning import LocationInput, TripRoute, TripSegment


class ItineraryRequest(BaseModel):
    origin: LocationInput
    destination: LocationInput
    departure_time: AwareDatetime | None = None
    arrival_time: AwareDatetime | None = None
    avoid_routes: list[str] = Field(default_factory=list, max_length=10)
    step_free: bool = False

    @model_validator(mode="after")
    def validate_time(self) -> Self:
        """Reject requests that specify both arrival and departure times."""
        if self.departure_time is not None and self.arrival_time is not None:
            raise ValueError("Use departure_time or arrival_time, not both")
        return self


class ElevatorDependency(BaseModel):
    equipment_id: str
    station_id: str
    station_name: str
    role: Literal["enter", "transfer", "exit"]
    serving: str | None = None
    # MTA's flag: another elevator gives the same access.
    redundant: bool
    # False when MTA's text does not say which direction the elevator serves.
    certain: bool
    status: Literal["out_of_service", "planned_outage", "no_reported_outage"]
    expected_restore_at: datetime | None = None
    alternative_route: str | None = None
    # Average over the last twelve published months, 0 to 1.
    availability: float | None = None


class ItinerarySegment(TripSegment):
    stop_names: list[str] = Field(default_factory=list)
    path: list[tuple[float, float]] = Field(default_factory=list)
    wait_seconds: int = 0
    express: bool = False
    live: bool = False


class Itinerary(TripRoute):
    segments: list[ItinerarySegment]
    departure_time: AwareDatetime
    arrival_time: AwareDatetime
    lines: list[str]
    live: bool = False
    elevators: list[ElevatorDependency] | None = None
    single_points_of_failure: int | None = None


class ItineraryResponse(BaseModel):
    itineraries: list[Itinerary]
    # Whether planned work is part of these times.
    includes_planned_work: bool
    includes_live_data: bool
    note: str | None = None


class CommuteRequest(BaseModel):
    origin: LocationInput
    destination: LocationInput
    arrive_by: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    depart_at: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    # Monday is 0.
    weekdays: list[int] = Field(default=[0, 1, 2, 3, 4], min_length=1, max_length=7)

    @model_validator(mode="after")
    def validate_commute(self) -> Self:
        """Require exactly one time and real weekdays."""
        if (self.arrive_by is None) == (self.depart_at is None):
            raise ValueError("Provide arrive_by or depart_at")
        if any(day not in range(7) for day in self.weekdays):
            raise ValueError("Weekdays are 0 (Monday) to 6 (Sunday)")
        return self


class CommuteRide(BaseModel):
    line: str
    from_name: str
    to_name: str


class CommuteTrip(BaseModel):
    departure_time: AwareDatetime
    arrival_time: AwareDatetime
    lines: list[str]
    rides: list[CommuteRide]


class CommuteAlert(BaseModel):
    id: str
    title: str
    lines: list[str]
    alert_type: str | None = None


class CommuteDay(BaseModel):
    date: date
    state: Literal[
        "normal", "slower", "changed", "no_route", "planned_work", "no_known_work"
    ]
    # Whether the day is computed from a schedule that includes planned work.
    computed: bool
    usual: CommuteTrip | None = None
    suggested: CommuteTrip | None = None
    # Minutes lost against the usual trip; negative when the day is quicker.
    extra_minutes: int | None = None
    # The same lines as usual on this day, when that is still possible.
    usual_lines: CommuteTrip | None = None
    usual_lines_extra_minutes: int | None = None
    alerts: list[CommuteAlert] = Field(default_factory=list)


class CommuteCalendar(BaseModel):
    days: list[CommuteDay]
    note: str | None = None
