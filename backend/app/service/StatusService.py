from backend.app.core.constants import SUBWAY_ROUTES
from backend.app.models import ServiceAlert, ServiceStatus
from backend.app.service.AlertService import AlertService

# Most significant first.
STATUS_BY_KIND = (
    ("suspension", "Suspended"),
    ("part_suspension", "Part Suspended"),
    ("reroute", "Rerouted"),
    ("delay", "Delays"),
    ("skip", "Service Change"),
    ("service_change", "Service Change"),
)


class StatusService:
    def __init__(self, alerts: AlertService):
        """Store the dependencies and initialize the state required by this component."""
        self.alerts = alerts

    async def get_status(self) -> list[ServiceStatus]:
        """Aggregate alerts into per-line service states while retaining freshness information."""
        alerts = await self.alerts.get_alerts()
        statuses: list[ServiceStatus] = []
        for route in SUBWAY_ROUTES:
            relevant = [
                alert for alert in alerts if route in alert.routes or not alert.routes
            ]
            statuses.append(
                ServiceStatus(
                    route=route,
                    status=(
                        self._status_for(relevant)
                        if self.alerts.data_status == "fresh"
                        else "Unknown"
                    ),
                    updated_at=self.alerts.repository.updated_at,
                    data_status=self.alerts.data_status,
                    alert_count=len(relevant),
                    alerts=relevant,
                )
            )
        return statuses

    @staticmethod
    def _status_for(alerts: list[ServiceAlert]) -> str:
        """Select the most significant reported service state for a line."""
        kinds = {alert.disruption_type for alert in alerts}
        for kind, status in STATUS_BY_KIND:
            if kind in kinds:
                return status
        # A known notice such as a closed entrance does not change train service.
        if any(alert.alert_type is None for alert in alerts):
            return "Service Change"
        return "Good Service"
