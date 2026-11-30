"""Itineraries, step-free access and the commute calendar on a small network."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from google.transit import gtfs_realtime_pb2

from backend.app.config import get_settings
from backend.app.container import build_services
from backend.app.core.errors import APIError
from backend.app.models.itinerary import CommuteRequest, ItineraryRequest
from backend.app.models.planning import LocationInput
from backend.app.service.directions import directions_in
from backend.app.sources.google.client import GoogleClient
from backend.app.sources.mta.client import MTAClient
from backend.app.sources.mta.live import LiveTrip, apply_live
from backend.app.sources.mta.timetable import NEW_YORK, DatedTrip

STATIONS = (
    "Complex ID,GTFS Stop ID,Stop Name,Borough,Daytime Routes,GTFS Latitude,"
    "GTFS Longitude,North Direction Label,South Direction Label,ADA,ADA Northbound,"
    "ADA Southbound\n"
    "1,A01,Alpha,M,A B,40.70,-74.00,Uptown,Brooklyn,1,1,1\n"
    "2,A02,Beta,M,A C,40.72,-74.00,Uptown,Brooklyn,1,1,1\n"
    "3,A03,Gamma,M,A B,40.74,-74.00,Uptown,Brooklyn,2,1,0\n"
    "4,C01,Delta,Q,C,40.72,-73.95,Queens,Manhattan,1,1,1\n"
    "2,C02,Beta,M,A C,40.72,-74.00,Queens,Manhattan,1,1,1\n"
    "9,Z01,Island,SI,SIR,40.60,-74.10,,,0,0,0\n"
)
CALENDAR = (
    "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
    "start_date,end_date\nD,1,1,1,1,1,1,1,20200101,20990101\n"
)


def clock(minutes):
    return f"{minutes // 60:02}:{minutes % 60:02}:00"


def schedule(lines):
    """Build an archive; `lines` is (route, [(stop, offset)], headsign), every 10 minutes."""
    trips = ["route_id,trip_id,service_id,trip_headsign"]
    calls = ["trip_id,stop_id,arrival_time,departure_time,stop_sequence"]
    for route, stops, headsign in lines:
        for start in range(0, 24 * 60, 10):
            side = stops[0][0][-1]
            trip = f"X-{headsign}_{start * 100:06}_{route}..{side}01R"
            trips.append(f"{route},{trip},D,{headsign}")
            for index, (stop, offset) in enumerate(stops):
                time = clock(start + offset)
                calls.append(f"{trip},{stop},{time},{time},{index}")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        output.writestr("calendar.txt", CALENDAR)
        output.writestr("trips.txt", "\n".join(trips))
        output.writestr("stop_times.txt", "\n".join(calls))
        output.writestr(
            "transfers.txt",
            "from_stop_id,to_stop_id,transfer_type,min_transfer_time\nA02,C02,2,120\n",
        )
    return buffer.getvalue()


A = ("A", [("A01N", 0), ("A02N", 5), ("A03N", 10)], "Gamma")
A_SOUTH = ("A", [("A03S", 0), ("A02S", 5), ("A01S", 10)], "Alpha")
B = ("B", [("A01N", 2), ("A03N", 27)], "Gamma")
C = ("C", [("C02N", 0), ("C01N", 8)], "Delta")
REGULAR = schedule([A, A_SOUTH, B, C])


def elevator(code, stop, lines, text, redundant=0):
    return {
        "equipmentno": code, "equipmenttype": "EL", "ADA": "Y", "isactive": "Y",
        "elevatorsgtfsstopid": stop, "linesservedbyelevator": lines,
        "serving": text, "shortdescription": "", "redundant": redundant,
        "alternativeroute": "Take the bus.",
    }


class World:
    def __init__(self):
        self.supplemented = REGULAR
        self.equipment, self.outages = [], []
        self.alerts = gtfs_realtime_pb2.FeedMessage()
        self.alerts.header.gtfs_realtime_version = "2.0"
        self.alerts.header.timestamp = int(datetime.now(UTC).timestamp())
        transport = httpx.MockTransport(self.respond)
        self.client = MTAClient(get_settings(), transport=transport)
        self.services = build_services(
            self.client, GoogleClient(get_settings(), transport=transport), None
        )

    def respond(self, request):
        url = str(request.url)
        if "39hk-dx4f" in url:
            return httpx.Response(200, text=STATIONS)
        if url.endswith("gtfs_subway.zip"):
            return httpx.Response(200, content=REGULAR)
        if url.endswith("gtfs_supplemented.zip"):
            if self.supplemented is None:
                return httpx.Response(503)
            return httpx.Response(200, content=self.supplemented)
        if "ene_equipments" in url:
            return httpx.Response(200, json=self.equipment)
        if "nyct_ene.json" in url:
            return httpx.Response(200, json=self.outages)
        if "rc78-7x78" in url:
            return httpx.Response(
                200,
                json=[
                    {"equipment_code": "E1", "availability": "0.9", "months": "12"},
                    {"equipment_code": "E2", "availability": "0.1", "months": "2"},
                ],
            )
        if "alerts" in url:
            return httpx.Response(200, content=self.alerts.SerializeToString())
        return httpx.Response(503)

    async def plan(self, origin="1", destination="3", **options):
        options.setdefault("departure_time", at(3, 9, 0))
        return await self.services.itinerary.plan(
            ItineraryRequest(
                origin=LocationInput(station_id=f"mta-complex:{origin}"),
                destination=LocationInput(station_id=f"mta-complex:{destination}"),
                **options,
            )
        )

    async def days(self, origin="1", destination="3", **options):
        options = options or {"depart_at": "09:00"}
        calendar = await self.services.commute.calendar(
            CommuteRequest(
                origin=LocationInput(station_id=f"mta-complex:{origin}"),
                destination=LocationInput(station_id=f"mta-complex:{destination}"),
                weekdays=list(range(7)),
                **options,
            )
        )
        return calendar.days


def at(days, hour, minute):
    day = datetime.now(NEW_YORK).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK)


@pytest.fixture
async def world():
    world = World()
    yield world
    await world.client.close()


async def test_best_trip_and_a_slower_alternative_on_another_line(world):
    result = await world.plan()
    assert result.includes_planned_work and not result.includes_live_data
    assert [i.lines for i in result.itineraries] == [["A"]]  # B is 17 minutes slower.
    trip = result.itineraries[0]
    assert (trip.departure_time, trip.arrival_time) == (at(3, 9, 0), at(3, 9, 10))
    assert trip.segments[0].stop_names == ["Alpha", "Beta", "Gamma"]
    avoided = await world.plan(avoid_routes=["a"])
    assert avoided.itineraries[0].lines == ["B"]


async def test_change_time_and_waiting_add_up_to_the_whole_trip(world):
    trip = (await world.plan("1", "4")).itineraries[0]
    assert trip.lines == ["A", "C"] and trip.transfer_count == 1
    total = sum(s.duration_seconds + s.wait_seconds for s in trip.segments)
    assert total == trip.duration_seconds
    change = trip.segments[1]
    assert (change.duration_seconds, change.wait_seconds) == (120, 180)


async def test_arrive_by_leaves_as_late_as_possible(world):
    result = await world.plan(departure_time=None, arrival_time=at(3, 9, 29))
    trip = result.itineraries[0]
    assert (trip.departure_time, trip.arrival_time) == (at(3, 9, 10), at(3, 9, 20))


async def test_walks_from_coordinates_and_unreachable_places(world):
    request = ItineraryRequest(
        origin=LocationInput(latitude=40.701, longitude=-74.0),
        destination=LocationInput(station_id="mta-complex:3"),
        departure_time=at(3, 9, 0),
    )
    trip = (await world.services.itinerary.plan(request)).itineraries[0]
    assert trip.segments[0].mode == "walking" and trip.departure_time > at(3, 9, 0)
    assert trip.segments[0].duration_seconds > 0
    with pytest.raises(APIError) as captured:
        await world.services.itinerary.plan(
            request.model_copy(
                update={"origin": LocationInput(latitude=0, longitude=0)}
            )
        )
    assert captured.value.status_code == 422


async def test_no_route_explains_what_is_not_searched(world):
    result = await world.plan("9", "3")
    assert result.itineraries == [] and "Ferry" in result.note


async def test_missing_supplement_is_reported_not_hidden(world):
    world.supplemented = None
    result = await world.plan()
    assert result.itineraries and result.includes_planned_work is False
    assert {d.computed for d in await world.days()} == {False}


async def test_dates_beyond_the_supplement_do_not_claim_planned_work(world):
    assert (await world.plan(departure_time=at(6, 9, 0))).includes_planned_work
    assert not (await world.plan(departure_time=at(7, 9, 0))).includes_planned_work


def impacts_request(trip):
    from backend.app.models.planning import TripImpactRequest, TripRoute

    return TripImpactRequest(
        route=TripRoute(**trip.model_dump()), departure_time=trip.departure_time
    )


async def test_alerts_at_stations_not_passed_do_not_affect_an_itinerary(world):
    alert = world.alerts.entity.add(id="x").alert
    alert.header_text.translation.add(text="Elevator work", language="en")
    alert.informed_entity.add(route_id="A", stop_id="A03")
    trip = (await world.plan("1", "2")).itineraries[0]
    trips = world.services.trip
    assert await trips.analyze_impacts(impacts_request(trip)) == []
    trip = (await world.plan("1", "3")).itineraries[0]
    assert (await trips.analyze_impacts(impacts_request(trip)))[0].scope == "segment"


# ---- Step-free -------------------------------------------------------------


def out(code, planned=False, start="01/01/2020 01:00:00 PM"):
    return {
        "equipment": code, "outagedate": start, "estimatedreturntoservice": None,
        "isupcomingoutage": "Y" if planned else "N",
    }


async def test_one_direction_accessibility_is_respected(world):
    assert (await world.plan("1", "3", step_free=True)).itineraries
    # Gamma is accessible northbound only, so the southbound trip cannot start there.
    result = await world.plan("3", "1", step_free=True)
    assert result.itineraries == [] and "step-free" in result.note


async def test_single_elevator_outage_blocks_but_a_backup_does_not(world):
    world.equipment = [
        elevator("E1", "A01", "A/B", "Street to uptown A/B platform"),
        elevator("E2", "A03", "A/B", "Street to uptown A/B platform", 1),
        elevator("E3", "A03", "A/B", "Street to uptown A/B platform", 1),
    ]
    trip = (await world.plan(step_free=True)).itineraries[0]
    assert {e.equipment_id: e.role for e in trip.elevators} == {
        "E1": "enter", "E2": "exit", "E3": "exit",
    }
    assert trip.single_points_of_failure == 1
    assert trip.elevators[0].status == "no_reported_outage"

    world.outages = [out("E2")]
    world.client._cache.clear()
    trip = (await world.plan(step_free=True)).itineraries[0]
    assert {e.equipment_id: e.status for e in trip.elevators}["E2"] == "out_of_service"

    world.outages = [out("E2"), out("E3")]
    world.client._cache.clear()
    assert (await world.plan(step_free=True)).itineraries == []

    world.outages = [out("E1")]
    world.client._cache.clear()
    assert (await world.plan(step_free=True)).itineraries == []
    assert (await world.plan()).itineraries, "other riders are unaffected"


async def test_planned_outage_counts_only_when_it_covers_the_trip(world):
    world.equipment = [elevator("E1", "A01", "A", "Street to uptown A platform")]
    start = at(2, 0, 0).strftime("%m/%d/%Y %I:%M:%S %p")
    world.outages = [out("E1", True, start)]
    assert (await world.plan(departure_time=at(1, 9, 0), step_free=True)).itineraries
    assert not (await world.plan(departure_time=at(3, 9, 0), step_free=True)).itineraries


async def test_elevator_direction_and_lines_decide_certainty(world):
    world.equipment = [
        elevator("UP", "A01", "A", "Street to uptown platform"),
        elevator("DOWN", "A01", "A", "Street to Brooklyn-bound platform"),
        elevator("UNREAD", "A01", "A", "Street to Nowhere-bound platform"),
        elevator("OTHER", "A01", "A", "Mezzanine to Z platform"),
        elevator("ELSEWHERE", "A02", "A", "Street to uptown platform"),
        elevator("NOTMINE", "A01", "7", "Street to mezzanine"),
    ]
    trip = (await world.plan("1", "3", step_free=True)).itineraries[0]
    assert {e.equipment_id: e.certain for e in trip.elevators} == {
        "UP": True, "UNREAD": False, "OTHER": False,
    }


async def test_elevators_to_the_rest_of_a_station_are_possible_not_dropped(world):
    world.equipment = [
        elevator("SHARED", "A01", "7", "Street to Brooklyn-bound 7 platform and rest of complex"),
        elevator("OTHER", "A01", "A/7", "Street to Brooklyn-bound 7 platform"),
        elevator("UNRELATED", "A01", "7", "Street to Brooklyn-bound 7 platform"),
    ]
    trip = (await world.plan("1", "3", step_free=True)).itineraries[0]
    assert {e.equipment_id: e.certain for e in trip.elevators} == {
        "SHARED": False, "OTHER": False,
    }
    assert trip.single_points_of_failure == 0


async def test_street_elevators_are_not_needed_to_change_trains(world):
    world.equipment = [
        elevator("STREET", "A02/C02", "A/C", "Street to mezzanine"),
        elevator("INNER", "A02/C02", "A/C", "Mezzanine to C platform"),
    ]
    trip = (await world.plan("1", "4", step_free=True)).itineraries[0]
    assert [e.equipment_id for e in trip.elevators if e.role == "transfer"] == ["INNER"]
    assert not [e for e in trip.elevators if e.equipment_id == "STREET"]


async def test_short_elevator_history_is_not_shown(world):
    world.equipment = [
        elevator("E1", "A01", "A", "Street to mezzanine"),
        elevator("E2", "A01", "A", "Street to mezzanine", 1),
    ]
    await world.services.itinerary.elevators.repository.load_availability()
    trip = (await world.plan(step_free=True)).itineraries[0]
    assert {e.equipment_id: e.availability for e in trip.elevators} == {
        "E1": 0.9, "E2": None,
    }


def test_directions_read_labels_headsigns_and_combined_names():
    read = lambda text: directions_in(
        text, {"Manhattan", "8 Av"}, {"Canarsie-Rockaway Pkwy", "Coney Island", "Bay Ridge"}
    )
    assert read("to 8 Av-bound platform") == {"N"}
    assert read("Canarsie-bound") == {"S"}
    assert read("Coney Island and Bay Ridge-bound platform") == {"S"}
    assert read("uptown and downtown") == {"N", "S"}
    assert read("Jamaica-bound") == set()


# ---- Live trains -----------------------------------------------------------


def dated(name, start):
    return DatedTrip(name, "A", "End", ("A01N", "A02N"), (start, start + 300), (start, start + 300))


def test_live_predictions_replace_cancel_and_add_trains():
    now = 10_000
    scheduled = [
        dated("X_000100_A..N01R", now + 60),
        dated("X_000200_A..N01R", now - 900),
        dated("X_000300_A..N01R", now + 900),
    ]
    live = [
        LiveTrip("000100_A..N", "A", ("A01N", "A02N"), (now + 200, now + 500), (now + 200, now + 500)),
        LiveTrip("000999_A..N", "A", ("A01N", "A02N"), (now + 50, now + 90), (now + 50, now + 90)),
    ]
    result = {t.trip_id: t for t in apply_live(scheduled, live, {"A"}, now)}
    assert set(result) == {"000100_A..N", "000999_A..N", "X_000300_A..N01R"}
    assert result["000100_A..N"].departures[0] == now + 200
    assert result["000100_A..N"].headsign == "End" and result["000100_A..N"].live
    # Without a fresh feed nothing is assumed canceled.
    kept = {t.trip_id for t in apply_live(scheduled, live, set(), now)}
    assert "X_000200_A..N01R" in kept


# ---- Commute calendar ------------------------------------------------------


async def test_calendar_is_normal_then_unclaimed_beyond_the_supplement(world):
    days = [d for d in await world.days(depart_at="23:59") if d.usual]
    states = {d.computed: d.state for d in days}
    assert states == {True: "normal", False: "no_known_work"}
    assert all(d.extra_minutes is None for d in days if not d.computed)


async def test_calendar_reports_a_slower_day_and_its_replacement(world):
    world.supplemented = schedule([A_SOUTH, B, C])  # No northbound A.
    day = next(d for d in await world.days() if d.computed)
    assert day.state == "slower"
    assert day.usual.lines == ["A"] and day.suggested.lines == ["B"]
    assert day.extra_minutes == 17 and day.usual_lines is None


async def test_calendar_separates_changed_lines_and_no_route(world):
    quick_b = ("B", [("A01N", 2), ("A03N", 12)], "Gamma")
    slow_a = ("A", [("A01N", 0), ("A02N", 5), ("A03N", 30)], "Gamma")
    world.supplemented = schedule([slow_a, quick_b, C, A_SOUTH])
    day = next(d for d in await world.days() if d.computed)
    assert day.state == "changed" and day.suggested.lines == ["B"]
    assert day.usual_lines_extra_minutes == 20

    other = World()
    other.supplemented = schedule([A_SOUTH, C])
    day = next(d for d in await other.days() if d.computed)
    assert day.state == "no_route" and day.suggested is None
    await other.client.close()


async def test_calendar_lists_only_relevant_planned_work(world):
    def add(name, title, kind="Planned - Suspended", stop="A02", route="A"):
        alert = world.alerts.entity.add(id=name).alert
        alert.header_text.translation.add(text=title, language="en")
        alert.informed_entity.add(route_id=route, stop_id=stop)
        value = kind.encode()
        inner = bytes([0x1A, len(value)]) + value
        alert.MergeFromString(bytes([0xCA, 0x3E, len(inner)]) + inner)

    add("mine", "Uptown [A] is suspended")
    add("opposite", "Brooklyn-bound [A] is suspended")
    add("elsewhere", "No [A] service", stop="C01")
    add("line", "No [C] service", route="C")
    add("skip", "Uptown [A] skips Beta", "Planned - Stops Skipped")
    add("unplanned", "Uptown [A] delays", "Delays")
    add("notice", "Entrance closed", "Station Notice")
    later = [d for d in await world.days() if not d.computed]
    assert all(d.state == "planned_work" for d in later)
    assert {a.id for d in later for a in d.alerts} == {"mine"}


async def test_commute_request_needs_exactly_one_valid_time():
    place = LocationInput(station_id="mta-complex:1")
    for bad in ({}, {"arrive_by": "09:00", "depart_at": "08:00"}, {"arrive_by": "25:00"}):
        with pytest.raises(ValueError):
            CommuteRequest(origin=place, destination=place, **bad)
    with pytest.raises(ValueError):
        CommuteRequest(origin=place, destination=place, depart_at="09:00", weekdays=[7])
