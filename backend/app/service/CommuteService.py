import asyncio
from datetime import UTC, date, datetime, timedelta

from backend.app.models import ServiceAlert
from backend.app.models.itinerary import (
    CommuteAlert,
    CommuteCalendar,
    CommuteDay,
    CommuteRequest,
    CommuteRide,
    CommuteTrip,
)
from backend.app.repository.StationRepository import StationRepository
from backend.app.repository.TimetableRepository import TimetableRepository
from backend.app.service.AlertService import AlertService
from backend.app.service.ItineraryService import (
    NO_ROUTE,
    SEARCH_SECONDS,
    Access,
    ItineraryService,
)
from backend.app.service.directions import directions_in
from backend.app.service.raptor import Journey
from backend.app.sources.mta.timetable import NEW_YORK

DAYS = 14
# Smaller shifts come from ordinary timetable rounding rather than planned work.
NOTICEABLE_SECONDS = 300


class CommuteService:
    def __init__(
        self,
        itineraries: ItineraryService,
        timetables: TimetableRepository,
        stations: StationRepository,
        alerts: AlertService,
    ):
        """Store the dependencies and initialize the state required by this component."""
        self.itineraries = itineraries
        self.timetables = timetables
        self.stations = stations
        self.alerts = alerts

    async def calendar(self, request: CommuteRequest) -> CommuteCalendar:
        """Compare the usual commute with each of the next two weeks."""
        origin = await self.itineraries.resolve(request.origin)
        destination = await self.itineraries.resolve(request.destination)
        arriving = request.arrive_by is not None
        hour, minute = map(int, (request.arrive_by or request.depart_at).split(":"))
        now = datetime.now(NEW_YORK)
        days = []
        for offset in range(DAYS):
            day = now.date() + timedelta(days=offset)
            when = datetime(
                day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK
            )
            if day.weekday() in request.weekdays and when > now:
                days.append(
                    await self._day(day, when, origin, destination, arriving, now)
                )
        unreachable = days and all(day.usual is None for day in days)
        return CommuteCalendar(days=days, note=NO_ROUTE if unreachable else None)

    async def _day(
        self,
        day: date,
        when: datetime,
        origin: Access,
        destination: Access,
        arriving: bool,
        now: datetime,
    ) -> CommuteDay:
        """Compute one day, claiming a delay only where the schedule includes planned work."""
        usual = await self._best("regular", when, origin, destination, arriving)
        computed = await self.timetables.has_planned_work(when)
        alerts = await self._alerts(usual, now) if usual else []
        if not computed:
            return CommuteDay(
                date=day,
                state="planned_work" if alerts else "no_known_work",
                computed=False,
                usual=self._trip(usual),
                alerts=alerts,
            )

        best = await self._best("supplemented", when, origin, destination, arriving)
        if best is None:
            return CommuteDay(
                date=day,
                state="no_route",
                computed=True,
                usual=self._trip(usual),
                alerts=alerts,
            )
        same = None
        if usual is not None:
            same = await self._best(
                "supplemented",
                when,
                origin,
                destination,
                arriving,
                frozenset(usual.routes),
            )
        lost = self._lost(usual, best, arriving)
        lost_same = self._lost(usual, same, arriving)
        if lost is not None and lost >= NOTICEABLE_SECONDS:
            state = "slower"
        elif usual is not None and (
            same is None or (lost_same or 0) >= NOTICEABLE_SECONDS
        ):
            state = "changed"
        else:
            state = "normal"
        # When the usual lines still work there is no reason to suggest others.
        suggested = same if state == "normal" and same is not None else best
        shown = lost_same if suggested is same else lost
        return CommuteDay(
            date=day,
            state=state,
            computed=True,
            usual=self._trip(usual),
            suggested=self._trip(suggested),
            extra_minutes=_minutes(shown),
            usual_lines=self._trip(same),
            usual_lines_extra_minutes=_minutes(lost_same),
            alerts=alerts,
        )

    async def _best(
        self,
        kind: str,
        when: datetime,
        origin: Access,
        destination: Access,
        arriving: bool,
        only: frozenset[str] | None = None,
    ) -> Journey | None:
        """Find the trip a rider would choose on one schedule."""
        moment = int(when.timestamp())
        start, end = (
            (moment - SEARCH_SECONDS, moment)
            if arriving
            else (moment, moment + SEARCH_SECONDS)
        )
        network = await self.timetables.network(kind, start, end)
        transfers = await self.timetables.transfers()
        journeys = await asyncio.to_thread(
            self.itineraries.find,
            network,
            origin,
            destination,
            transfers,
            moment,
            arriving,
            frozenset(),
            None,
            only,
        )
        return journeys[-1] if journeys else None

    @staticmethod
    def _lost(
        usual: Journey | None, other: Journey | None, arriving: bool
    ) -> int | None:
        """Return seconds lost: an earlier start when arriving by, a later arrival otherwise."""
        if usual is None or other is None:
            return None
        if arriving:
            return usual.departure - other.departure
        return other.arrival - usual.arrival

    async def _alerts(self, usual: Journey, now: datetime) -> list[CommuteAlert]:
        """List service changes that touch the usual trip while it runs."""
        start = datetime.fromtimestamp(usual.departure, UTC)
        end = datetime.fromtimestamp(usual.arrival, UTC)
        # An unplanned problem now says nothing about a later trip.
        happening = start - now <= timedelta(hours=2)
        headsigns = await self.timetables.headsigns()
        alerts = await self.alerts.get_alerts(at=start, window_end=end)
        return [
            CommuteAlert(
                id=alert.id,
                title=alert.title,
                lines=[r for r in alert.routes if r in usual.routes],
                alert_type=alert.alert_type,
            )
            for alert in alerts
            if alert.disruption_type != "other"
            and (alert.is_planned or happening)
            and self._touches(alert, usual, headsigns)
        ]

    def _touches(
        self, alert: ServiceAlert, journey: Journey, headsigns: dict[str, set[str]]
    ) -> bool:
        """Tell whether an alert concerns a train, direction and station of a journey."""
        for route, leg in zip(journey.routes, journey.legs):
            if alert.routes and route not in alert.routes:
                continue
            stops = leg.trip.stops[leg.board : leg.alight + 1]
            if self._opposite(alert.title, stops[0], headsigns):
                continue
            # Skipped stops and boarding changes matter only where the rider gets on or off.
            local = alert.disruption_type in {"skip", "service_change"}
            used = {
                self.stations.resolve_stop_id(stop)
                for stop in ((stops[0], stops[-1]) if local else stops)
            }
            if alert.scope == "line" or used & set(alert.station_ids):
                return True
        return False

    def _opposite(
        self, title: str, platform: str, headsigns: dict[str, set[str]]
    ) -> bool:
        """Tell whether an alert names only the other direction of travel."""
        row = self.stations.platform(platform)
        if row is None:
            return False
        # Only the first line says which trains change; later ones give alternatives.
        named = directions_in(
            title.partition("\n")[0].replace("[", "").replace("]", ""),
            {row.north_direction_label, *headsigns.get(f"{platform[:-1]}N", ())},
            {row.south_direction_label, *headsigns.get(f"{platform[:-1]}S", ())},
        )
        return bool(named) and platform[-1] not in named

    def _trip(self, journey: Journey | None) -> CommuteTrip | None:
        """Summarize a journey for the calendar."""
        if journey is None:
            return None
        return CommuteTrip(
            departure_time=datetime.fromtimestamp(journey.departure, UTC),
            arrival_time=datetime.fromtimestamp(journey.arrival, UTC),
            lines=list(journey.routes),
            rides=[
                CommuteRide(
                    line=route,
                    from_name=self._name(leg.trip.stops[leg.board]),
                    to_name=self._name(leg.trip.stops[leg.alight]),
                )
                for route, leg in zip(journey.routes, journey.legs)
            ],
        )

    def _name(self, stop: str) -> str:
        """Return the rider-facing name of a platform's station."""
        row = self.stations.platform(stop)
        return row.name if row else stop


def _minutes(value: int | None) -> int | None:
    """Round seconds to whole minutes."""
    return None if value is None else round(value / 60)
