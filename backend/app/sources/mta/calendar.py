from datetime import date


class ServiceCalendar:
    """Which GTFS service IDs run on a date, including holiday and supplement exceptions."""

    WEEKDAYS = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )

    def __init__(self) -> None:
        """Start with no services."""
        self._weekly: dict[str, tuple[set[int], str, str]] = {}
        self._exceptions: dict[str, dict[str, str]] = {}

    def add_week(self, row: dict[str, str]) -> None:
        """Read one calendar.txt record."""
        days = {i for i, name in enumerate(self.WEEKDAYS) if row[name] == "1"}
        self._weekly[row["service_id"]] = (days, row["start_date"], row["end_date"])

    def add_exception(self, row: dict[str, str]) -> None:
        """Read one calendar_dates.txt record."""
        self._exceptions.setdefault(row["date"], {})[row["service_id"]] = row[
            "exception_type"
        ]

    def services_on(self, day: str) -> frozenset[str]:
        """Return the service IDs running on a YYYYMMDD date."""
        try:
            weekday = date(int(day[:4]), int(day[4:6]), int(day[6:8])).weekday()
        except ValueError:
            return frozenset()
        active = {
            service
            for service, (days, start, end) in self._weekly.items()
            if weekday in days and start <= day <= end
        }
        for service, kind in self._exceptions.get(day, {}).items():
            if kind == "1":
                active.add(service)
            else:
                active.discard(service)
        return frozenset(active)
