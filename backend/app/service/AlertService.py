from datetime import UTC, datetime

from backend.app.core.constants import canonical_route
from backend.app.core.errors import APIError
from backend.app.models import ServiceAlert
from backend.app.repository.AlertRepository import AlertRepository
from backend.app.repository.StationRepository import StationRepository
from backend.app.sources.mta.alerts import MTAAlert

# Matched in order against MTA's alert type, e.g. "Planned - Part Suspended".
ALERT_TYPE_WORDS = (
    ("part suspend", "part_suspension"),
    ("suspend", "suspension"),
    ("rerout", "reroute"),
    ("skipped", "skip"),
    ("delay", "delay"),
    ("slow speed", "delay"),
    ("reduced service", "delay"),
    ("express to local", "service_change"),
    ("local to express", "service_change"),
    ("boarding change", "service_change"),
    ("extra transfer", "service_change"),
    ("schedule", "service_change"),
    ("no midday service", "service_change"),
    ("no overnight service", "service_change"),
    ("no weekend service", "service_change"),
    ("trains", "service_change"),
)


class AlertService:
    def __init__(self, repository: AlertRepository, stations: StationRepository):
        """Store the dependencies and initialize the state required by this component."""
        self.repository = repository
        self.stations = stations

    async def get_alerts(
        self,
        route: str | None = None,
        station_id: str | None = None,
        at: datetime | None = None,
        window_end: datetime | None = None,
    ) -> list[ServiceAlert]:
        """Return normalized alerts filtered by line, station and the requested time window."""
        await self.stations.ensure_loaded()
        items = await self.repository.find_active(at, window_end)
        alerts = [self._normalize_alert(item) for item in items]
        if route:
            alerts = [
                item
                for item in alerts
                if canonical_route(route) in item.routes or not item.routes
            ]
        if station_id:
            station = self.stations.get(station_id)
            if station is None:
                raise APIError(404, "Station not found")
            alerts = [
                item
                for item in alerts
                if station_id in item.station_ids
                or (
                    item.scope == "line"
                    and (not item.routes or set(station.routes) & set(item.routes))
                )
            ]
        return alerts

    @property
    def data_status(self) -> str:
        """Describe whether the alert snapshot is fresh, stale or missing its source timestamp.

        MTA only advances the alert feed header when alerts change, so freshness is
        judged by when the feed was last downloaded successfully, not by the header.
        """
        if self.repository.updated_at is None:
            return "unknown"
        checked = getattr(self.repository, "checked_at", None) or self.repository.updated_at
        age = (datetime.now(UTC) - checked).total_seconds()
        return (
            "fresh"
            if -60 <= age <= self.repository.client.settings.feed_max_age_seconds
            else "stale"
        )

    def _normalize_alert(self, item: MTAAlert) -> ServiceAlert:
        """Map source alert fields and stop identifiers into the public application model."""
        station_ids = sorted(
            {
                canonical_id
                for stop_id in item.stop_ids
                if (canonical_id := self.stations.resolve_stop_id(stop_id))
            }
        )
        routes = sorted({canonical_route(route) for route in item.routes})
        return ServiceAlert(
            id=item.id,
            cause=item.cause,
            direction_ids=list(item.direction_ids),
            updated_at=self.repository.updated_at,
            is_stale=self.data_status != "fresh",
            scope=(
                "line"
                if item.route_scoped
                else ("station" if station_ids else "unknown")
            ),
            disruption_type=self._disruption_type(
                item.effect, item.title, item.alert_type
            ),
            alert_type=item.alert_type,
            is_planned=(item.alert_type or "").startswith("Planned"),
            title=item.title,
            description=item.description,
            routes=routes,
            station_ids=station_ids,
            effect=item.effect,
            starts_at=item.starts_at,
            ends_at=item.ends_at,
        )

    @staticmethod
    def _disruption_type(effect: str, title: str, alert_type: str | None = None) -> str:
        """Classify the disruption, preferring MTA's alert type over generic fields and wording."""
        kind = (alert_type or "").casefold()
        if kind:
            return next(
                (result for word, result in ALERT_TYPE_WORDS if word in kind), "other"
            )
        if effect == "NO_SERVICE" or "suspend" in title.casefold():
            return "suspension"
        if effect == "DETOUR" or "rerout" in title.casefold():
            return "reroute"
        if (
            effect in {"SIGNIFICANT_DELAYS", "REDUCED_SERVICE"}
            or "delay" in title.casefold()
        ):
            return "delay"
        if effect in {"STOP_MOVED", "MODIFIED_SERVICE"}:
            return "service_change"
        return "other"
