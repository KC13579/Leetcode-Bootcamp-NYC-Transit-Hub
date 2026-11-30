import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import httpx

from backend.app.core.errors import APIError
from backend.app.sources.mta.client import MTAClient

MIN_HISTORY_MONTHS = 6


@dataclass(frozen=True)
class Outage:
    start: datetime | None
    restore: datetime | None
    planned: bool


@dataclass(frozen=True)
class Elevator:
    equipment_id: str
    stop_ids: frozenset[str]
    lines: frozenset[str]
    serving: str
    # Everything MTA writes about the elevator, for reading directions and lines.
    text: str
    redundant: bool
    from_street: bool
    alternative_route: str | None
    outages: tuple[Outage, ...]


class ElevatorRepository:
    def __init__(self, client: MTAClient):
        """Store the dependencies and initialize the state required by this component."""
        self.client = client
        self._history: dict[str, float] = {}
        self._history_day: date | None = None
        self._history_task: asyncio.Task | None = None

    async def elevators(self) -> list[Elevator]:
        """Join accessible elevators with their reported and planned outages."""
        inventory, outages = await asyncio.gather(
            self.client.get_json_feed(
                "nyct%2Fnyct_ene_equipments.json", ttl_seconds=3600
            ),
            self.client.get_json_feed("nyct%2Fnyct_ene.json"),
        )
        reported: dict[str, list[Outage]] = {}
        for row in outages:
            reported.setdefault(str(row.get("equipment")), []).append(
                Outage(
                    self._time(row.get("outagedate")),
                    self._time(row.get("estimatedreturntoservice")),
                    row.get("isupcomingoutage") == "Y",
                )
            )
        result = []
        for row in inventory:
            if (
                row.get("equipmenttype") != "EL"
                or row.get("ADA") != "Y"
                or row.get("isactive") == "N"
            ):
                continue
            short = row.get("shortdescription") or ""
            serving = row.get("serving") or short
            result.append(
                Elevator(
                    equipment_id=str(row.get("equipmentno")),
                    stop_ids=self._split(row.get("elevatorsgtfsstopid")),
                    lines=self._split(row.get("linesservedbyelevator")),
                    serving=serving.strip(),
                    text=f"{serving} | {short}",
                    redundant=str(row.get("redundant")) == "1",
                    from_street=bool(
                        re.search(r"\bstreet\b|corner|entrance", f"{short} {serving}", re.I)
                    ),
                    alternative_route=row.get("alternativeroute") or None,
                    outages=tuple(reported.get(str(row.get("equipmentno")), ())),
                )
            )
        return result

    def availability(self) -> dict[str, float]:
        """Return known past availability without making a trip wait for it."""
        today = date.today()
        if self._history_day != today and self._history_task is None:
            self._history_task = asyncio.create_task(self.load_availability())
        return self._history

    async def load_availability(self) -> None:
        """Load each elevator's average availability over the last twelve published months."""
        month = date.today().replace(day=1)
        since = month.replace(year=month.year - 1)
        try:
            rows = await self.client.get_elevator_history(since.isoformat())
            history = {}
            for row in rows:
                try:
                    if int(row["months"]) >= MIN_HISTORY_MONTHS:
                        history[str(row["equipment_code"])] = float(row["availability"])
                except (KeyError, TypeError, ValueError):
                    continue
            self._history = history
        except (APIError, httpx.HTTPError):
            pass
        finally:
            self._history_day = date.today()
            self._history_task = None

    @staticmethod
    def _split(value: object) -> frozenset[str]:
        """Split a slash-separated MTA field."""
        return frozenset(x.strip() for x in str(value or "").split("/") if x.strip())

    @staticmethod
    def _time(value: object) -> datetime | None:
        """Parse a New York provider timestamp."""
        try:
            local = datetime.strptime(str(value), "%m/%d/%Y %I:%M:%S %p")
        except ValueError:
            return None
        return local.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(UTC)
