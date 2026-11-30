from datetime import UTC, datetime

from backend.app.core.constants import SUBWAY_ROUTES, canonical_route
from backend.app.core.errors import APIError
from backend.app.models.planning import ReroutePattern
from backend.app.repository.RerouteRepository import PatternEvidence, RerouteRepository
from backend.app.repository.StationRepository import StationRepository
from backend.app.service.AlertService import AlertService

# A larger gap from every usual pattern means the trip is simply not comparable.
MAX_PATTERN_CHANGES = 12
CHANGE_KINDS = {
    "reroute",
    "suspension",
    "part_suspension",
    "skip",
    "service_change",
}


class RerouteService:
    def __init__(
        self,
        repository: RerouteRepository,
        stations: StationRepository,
        alerts: AlertService,
    ):
        """Store the dependencies and initialize the state required by this component."""
        self.repository = repository
        self.stations = stations
        self.alerts = alerts

    async def find_patterns(
        self, route_id: str, direction: str | None
    ) -> list[ReroutePattern]:
        """Return trip-pattern evidence while distinguishing explicit changes from incomplete data."""
        route_id = canonical_route(route_id)
        if route_id not in SUBWAY_ROUTES:
            raise APIError(404, "Subway route not found.")
        if direction not in {None, "0", "1"}:
            raise APIError(422, "Direction must be 0 (northbound) or 1 (southbound).")
        await self.stations.ensure_loaded()
        alerts = await self.alerts.get_alerts(route=route_id)
        relevant = [
            alert
            for alert in alerts
            if alert.disruption_type in CHANGE_KINDS
            and (
                direction is None
                or not alert.direction_ids
                or direction in alert.direction_ids
            )
        ]
        evidence = await self.repository.find_patterns(route_id, direction)
        results = []
        for item in evidence:
            trip_alerts = [
                alert
                for alert in relevant
                if not alert.direction_ids or item.direction in alert.direction_ids
            ]
            expected = self._canonical(item.listed_stops)
            skipped = self._canonical(item.skipped_stops)
            added, basis = None, item.basis
            if item.canceled:
                expected = []
                if len(item.normal_patterns) == 1 and basis == "trip":
                    skipped = self._canonical(list(next(iter(item.normal_patterns))))
            else:
                change = self._compare(item, expected)
                if change is None:
                    basis = "none"
                else:
                    inferred, added = change
                    skipped = list(dict.fromkeys(skipped + inferred))
            # Trips that match the schedule carry no news unless an alert names them;
            # trips that cannot be compared stay visible as unknown.
            if not (
                trip_alerts or skipped or added or item.canceled or basis == "none"
            ):
                continue
            age = (
                (datetime.now(UTC) - item.updated_at).total_seconds()
                if item.updated_at
                else None
            )
            fresh = (
                age is not None
                and -60 <= age <= self.repository.client.settings.feed_max_age_seconds
            )
            results.append(
                ReroutePattern(
                    route_id=route_id,
                    trip_id=item.trip_id,
                    direction=item.direction,
                    expected_station_ids=expected or ([] if item.canceled else None),
                    skipped_station_ids=skipped or None,
                    added_station_ids=added or None,
                    basis=basis,
                    alert_ids=[alert.id for alert in trip_alerts],
                    updated_at=item.updated_at,
                    evidence_status=(
                        "partial" if fresh and (basis != "none" or skipped) else "unknown"
                    ),
                )
            )
        if not results and relevant:
            results.append(
                ReroutePattern(
                    route_id=route_id,
                    direction=direction,
                    alert_ids=[a.id for a in relevant],
                    evidence_status="unknown",
                )
            )
        return results

    def _compare(
        self, item: PatternEvidence, expected: list[str]
    ) -> tuple[list[str], list[str]] | None:
        """Return skipped and added stations, or None when no schedule gives one clear answer.

        Only the stretch between the first and last scheduled stations still listed is
        compared: stations before it may already be served and a missing tail is not
        evidence of a skip. Stations are compared instead of platforms, so a track
        change inside one complex is not a change for riders.
        """
        listed = set(expected)
        differences: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
        for pattern in item.normal_patterns:
            normal = self._canonical(list(pattern))
            shared = [i for i, station in enumerate(normal) if station in listed]
            if not shared:
                continue
            stretch = normal[shared[0] : shared[-1] + 1]
            skipped = tuple(s for s in stretch if s not in listed)
            added = tuple(s for s in expected if s not in normal)
            differences.add((skipped, added))
        if not differences:
            return None
        if ((), ()) in differences:
            return [], []
        smallest = min(len(s) + len(a) for s, a in differences)
        best = [d for d in differences if len(d[0]) + len(d[1]) == smallest]
        if len(best) > 1 or (item.basis == "pattern" and smallest > MAX_PATTERN_CHANGES):
            return None
        return list(best[0][0]), list(best[0][1])

    def _canonical(self, stops: list[str]) -> list[str]:
        """Resolve source stop IDs and collapse adjacent platforms belonging to the same station."""
        result = []
        for stop in stops:
            canonical = self.stations.resolve_stop_id(stop)
            if canonical and (not result or result[-1] != canonical):
                result.append(canonical)
        return result
