import csv
import io
from dataclasses import dataclass


@dataclass(frozen=True)
class MTAStationRow:
    complex_id: str
    stop_id: str
    name: str
    borough: str
    routes: tuple[str, ...]
    latitude: float
    longitude: float
    north_direction_label: str | None
    south_direction_label: str | None
    ada: str | None = None
    ada_north: bool = False
    ada_south: bool = False


def parse_station_rows(csv_text: str) -> list[MTAStationRow]:
    """Convert MTA station CSV rows into typed source records."""
    rows: list[MTAStationRow] = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        stop_id = (row.get("GTFS Stop ID") or "").strip()
        complex_id = (row.get("Complex ID") or "").strip()
        if not stop_id or not complex_id:
            continue
        rows.append(
            MTAStationRow(
                complex_id=complex_id,
                stop_id=stop_id,
                ada_north=(row.get("ADA Northbound") or "").strip() == "1",
                ada_south=(row.get("ADA Southbound") or "").strip() == "1",
                ada=(row.get("ADA") or "").strip() or None,
                name=(row.get("Stop Name") or "Unknown station").strip(),
                borough=(row.get("Borough") or "").strip(),
                routes=tuple((row.get("Daytime Routes") or "").split()),
                latitude=float(row["GTFS Latitude"]),
                longitude=float(row["GTFS Longitude"]),
                north_direction_label=(row.get("North Direction Label") or "").strip()
                or None,
                south_direction_label=(row.get("South Direction Label") or "").strip()
                or None,
            )
        )
    return rows
