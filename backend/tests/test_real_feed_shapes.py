"""Regression tests shaped like the real MTA feeds rather than ideal GTFS data."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from google.transit import gtfs_realtime_pb2

from backend.app.config import get_settings
from backend.app.repository.AlertRepository import AlertRepository
from backend.app.repository.ArrivalRepository import ArrivalRepository
from backend.app.repository.RerouteRepository import RerouteRepository
from backend.app.repository.StationRepository import StationRepository
from backend.app.service.AlertService import AlertService
from backend.app.service.ArrivalService import ArrivalService
from backend.app.service.RerouteService import RerouteService
from backend.app.service.StatusService import StatusService
from backend.app.sources.mta.client import MTAClient

STATIONS = (
    "Complex ID,GTFS Stop ID,Stop Name,Borough,Daytime Routes,GTFS Latitude,"
    "GTFS Longitude,North Direction Label,South Direction Label\n"
    "1,701,First,Q,7,40.7,-74,Queens,Manhattan\n"
    "2,702,Second,Q,7,40.71,-74,Queens,Manhattan\n"
    "3,703,Third,Q,7,40.72,-74,Queens,Manhattan\n"
    "4,704,Fourth,Q,7,40.73,-74,Queens,Manhattan\n"
    "5,G11,Local,Q,M R,40.74,-74,Forest Hills,Manhattan\n"
    "1,R16,First,Q,N,40.7,-74,Astoria,Brooklyn\n"
)


def feed():
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "2.0"
    message.header.timestamp = int(datetime.now(UTC).timestamp())
    return message


def add_trip(message, trip_id, route, stops, start_date="20261130"):
    update = message.entity.add(id=trip_id).trip_update
    update.trip.trip_id = trip_id
    update.trip.route_id = route
    update.trip.start_date = start_date
    for index, stop in enumerate(stops):
        item = update.stop_time_update.add(stop_id=stop)
        when = datetime.now(UTC) + timedelta(minutes=5 + index)
        item.arrival.time = int(when.timestamp())


def add_alert(message, alert_id, alert_type, title, route="7"):
    alert = message.entity.add(id=alert_id).alert
    alert.header_text.translation.add(text=title, language="en")
    alert.informed_entity.add(route_id=route)
    # Extension 1001 (Mercury), field 3: alert_type, as MTA encodes it.
    value = alert_type.encode()
    inner = bytes([0x1A, len(value)]) + value
    alert.MergeFromString(bytes([0xCA, 0x3E, len(inner)]) + inner)


def static_zip():
    trips = {
        "AFA26GEN-7-Weekday-00_090000_7..N35R": ("Weekday", "7", "701 702 703 704"),
        "AFA26GEN-7-Weekday-00_090000_7..N36R": ("Weekday", "7", "701 703 704"),
        "AFA26GEN-7-Weekday-00_091000_7..N35R": ("Weekday", "7", "701 702 703 704"),
        "AFA26GEN-7-Sunday-00_091000_7..N35R": ("Sunday", "7", "701 704"),
    }
    stop_times = ["trip_id,stop_id,stop_sequence"]
    rows = ["route_id,trip_id,service_id"]
    for trip_id, (service, route, stops) in trips.items():
        rows.append(f"{route},{trip_id},{service}")
        for index, stop in enumerate(stops.split()):
            stop_times.append(f"{trip_id},{stop}N,{index}")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("trips.txt", "\n".join(rows))
        archive.writestr("stop_times.txt", "\n".join(stop_times))
        archive.writestr(
            "calendar.txt",
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
            "start_date,end_date\n"
            "Weekday,1,1,1,1,1,0,0,20261101,20270515\n"
            "Sunday,0,0,0,0,0,0,1,20261101,20270515\n",
        )
        archive.writestr(
            "calendar_dates.txt",
            "service_id,date,exception_type\nWeekday,20261126,2\nSunday,20261126,1\n",
        )
    return buffer.getvalue()


class Upstream:
    """Serve feeds by URL fragment so each test can choose what MTA publishes."""

    def __init__(self):
        self.feeds = {}
        self.failing = set()
        self.client = MTAClient(
            get_settings(), transport=httpx.MockTransport(self.respond)
        )
        self.stations = StationRepository(self.client)
        self.alerts = AlertService(AlertRepository(self.client), self.stations)

    def respond(self, request):
        url = str(request.url)
        if any(part in url for part in self.failing):
            return httpx.Response(503)
        if "39hk-dx4f" in url:
            return httpx.Response(200, text=STATIONS)
        if url.endswith("gtfs_subway.zip"):
            return httpx.Response(200, content=static_zip())
        name = url.rsplit("%2F", 1)[-1]
        return httpx.Response(
            200, content=self.feeds.get(name, feed()).SerializeToString()
        )


@pytest.fixture
async def mta():
    upstream = Upstream()
    yield upstream
    await upstream.client.close()


@pytest.mark.parametrize(
    "alert_type,kind,status,planned",
    [
        ("Delays", "delay", "Delays", False),
        ("Planned - Stops Skipped", "skip", "Service Change", True),
        ("Planned - Part Suspended", "part_suspension", "Part Suspended", True),
        ("Planned - Suspended", "suspension", "Suspended", True),
        ("Planned - Reroute", "reroute", "Rerouted", True),
        ("Planned - Express to Local", "service_change", "Service Change", True),
        ("Station Notice", "other", "Good Service", False),
    ],
)
async def test_mercury_alert_type_drives_status(mta, alert_type, kind, status, planned):
    mta.feeds["subway-alerts"] = feed()
    # The wording mentions delays; the official type must win over it.
    add_alert(mta.feeds["subway-alerts"], "a", alert_type, "Notice about delays")
    alert = (await mta.alerts.get_alerts(route="7X"))[0]
    assert (alert.alert_type, alert.disruption_type) == (alert_type, kind)
    assert alert.is_planned is planned
    statuses = await StatusService(mta.alerts).get_status()
    assert next(s.status for s in statuses if s.route == "7") == status


async def test_arrivals_include_lines_outside_daytime_service(mta):
    mta.feeds["gtfs-ace"] = feed()
    add_trip(mta.feeds["gtfs-ace"], "1_E..N", "E", ["G11N"])
    service = ArrivalService(ArrivalRepository(mta.client), mta.stations)
    assert [a.route for a in await service.get_arrivals("mta-complex:5", 20)] == ["E"]


async def test_optional_feed_failure_does_not_hide_the_stations_own_trains(mta):
    mta.feeds["gtfs-nqrw"] = feed()
    add_trip(mta.feeds["gtfs-nqrw"], "1_R..N", "R", ["G11N"])
    mta.failing = {"gtfs-l"}
    service = ArrivalService(ArrivalRepository(mta.client), mta.stations)
    assert len(await service.get_arrivals("mta-complex:5", 20)) == 1
    mta.failing = {"gtfs-nqrw"}
    mta.client._cache.clear()
    with pytest.raises(httpx.HTTPError):
        await service.get_arrivals("mta-complex:5", 20)


async def test_express_lines_platform_labels_and_per_route_limit(mta):
    mta.feeds["gtfs"], mta.feeds["gtfs-nqrw"] = feed(), feed()
    for index in range(4):
        add_trip(mta.feeds["gtfs"], f"{index}_7X..N", "7X", ["701N"])
    add_trip(mta.feeds["gtfs-nqrw"], "9_N..N", "N", ["R16N"])
    service = ArrivalService(ArrivalRepository(mta.client), mta.stations)
    arrivals = await service.get_arrivals("mta-complex:1", 20, 2)
    sevens = [a for a in arrivals if a.route == "7"]
    assert len(sevens) == 2 and all(a.express for a in sevens)
    assert {a.route: a.destination for a in arrivals} == {"7": "Queens", "N": "Astoria"}


def reroutes(mta):
    return RerouteService(RerouteRepository(mta.client), mta.stations, mta.alerts)


async def test_reroute_matches_realtime_ids_and_infers_skips(mta):
    mta.feeds["gtfs"] = feed()
    add_trip(mta.feeds["gtfs"], "091000_7..N35R", "7", ["701N", "703N", "704N"])
    result = (await reroutes(mta).find_patterns("7", None))[0]
    assert result.basis == "trip"
    assert result.skipped_station_ids == ["mta-complex:2"]


async def test_truncated_trip_id_accepts_any_matching_schedule(mta):
    mta.feeds["gtfs"] = feed()
    add_trip(mta.feeds["gtfs"], "090000_7..N", "7", ["701N", "703N", "704N"])
    assert await reroutes(mta).find_patterns("7", None) == []


async def test_missing_head_and_tail_are_not_skips(mta):
    mta.feeds["gtfs"] = feed()
    add_trip(mta.feeds["gtfs"], "091000_7..N35R", "7", ["702N", "703N"])
    assert await reroutes(mta).find_patterns("7", None) == []


async def test_holiday_service_replaces_the_weekday_schedule(mta):
    mta.feeds["gtfs"] = feed()
    add_trip(
        mta.feeds["gtfs"], "091000_7..N35R", "7", ["701N", "704N"], "20261126"
    )
    assert await reroutes(mta).find_patterns("7", None) == []


async def test_unscheduled_trip_uses_line_patterns_or_stays_unknown(mta):
    mta.feeds["gtfs"] = feed()
    add_trip(mta.feeds["gtfs"], "555_7X..N", "7X", ["701N", "703N"])
    assert await reroutes(mta).find_patterns("7", None) == []
    mta.feeds["gtfs"] = feed()
    add_trip(mta.feeds["gtfs"], "556_7X..N", "7X", ["G11N"])
    mta.client._cache.clear()
    result = (await reroutes(mta).find_patterns("7", None))[0]
    assert (result.basis, result.evidence_status) == ("none", "unknown")
    assert result.skipped_station_ids is None


async def test_stale_copy_is_served_but_never_reported_as_fresh(mta):
    mta.feeds["subway-alerts"] = feed()
    await mta.alerts.get_alerts()
    entry = next(v for k, v in mta.client._cache.items() if "alerts" in k)
    entry.expires_at = 0
    entry.fetched_at -= timedelta(minutes=10)
    mta.failing = {"subway-alerts"}
    statuses = await StatusService(mta.alerts).get_status()
    assert mta.alerts.data_status == "stale"
    assert {s.status for s in statuses} == {"Unknown"}
    entry.stale_until = 0
    with pytest.raises(httpx.HTTPError):
        await mta.alerts.get_alerts()
