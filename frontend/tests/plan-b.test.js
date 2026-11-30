import assert from "node:assert/strict";
import test from "node:test";

import { adaptItineraries } from "../src/data/tripAdapter.js";
import { advice, summarize } from "../src/utils/commute.js";
import { elevatorRisk } from "../src/utils/elevators.js";
import { calendarDayLabel, clockOptions } from "../src/utils/time.js";
import { affectsService, tripNotices } from "../src/utils/trips.js";

const ride = (line) => ({
  mode: "subway",
  route_id: line,
  duration_seconds: 600,
  departure_time: "2026-12-01T14:00:00Z",
  arrival_time: "2026-12-01T14:10:00Z",
  boarding_stop_name: "A",
  alighting_stop_name: "C",
  stop_names: ["A", "B", "C"],
  path: [[1, 2]],
  wait_seconds: 0,
});
const change = {
  mode: "walking",
  duration_seconds: 120,
  wait_seconds: 240,
  boarding_stop_name: "C",
  alighting_stop_name: "C",
  path: [],
};
const itinerary = (segments, extra = {}) => ({
  segments,
  lines: segments.filter((s) => s.route_id).map((s) => s.route_id),
  duration_seconds: 1560,
  transfer_count: 1,
  departure_time: "2026-12-01T14:00:00Z",
  arrival_time: "2026-12-01T14:26:00Z",
  single_points_of_failure: null,
  elevators: null,
  ...extra,
});

test("itineraries keep every stop, the change and its waiting time", () => {
  const [trip] = adaptItineraries(
    { itineraries: [itinerary([ride("A"), change, ride("C")])], includes_planned_work: true },
    {},
    {},
  );
  assert.deepEqual(trip.steps.map((step) => step.type), ["subway", "transfer", "subway"]);
  assert.deepEqual(trip.steps[0].stops, ["A", "B", "C"]);
  assert.equal(trip.steps[1].waitDuration, 4);
  assert.deepEqual(trip.lines, ["A", "C"]);
});

test("planned work already in the schedule is not a second warning", () => {
  const alert = { id: "x", title: "t", routes: ["A"], disruption_type: "skip", is_planned: true };
  const impacts = [{ segment_index: 0, alert_ids: ["x"], description: "", scope: "segment" }];
  const trip = { lines: ["A"], route: { segments: [ride("A")] }, impacts };
  assert.equal(affectsService(tripNotices({ ...trip, includesPlannedWork: true }, [alert])[0]), false);
  assert.equal(affectsService(tripNotices({ ...trip, includesPlannedWork: false }, [alert])[0]), true);
});

const lift = (id, extra) => ({
  equipment_id: id,
  redundant: false,
  certain: true,
  status: "no_reported_outage",
  ...extra,
});

test("elevator risk counts single points of failure and lists the weakest first", () => {
  assert.equal(elevatorRisk([]).summary, "No elevators are listed for this trip.");
  assert.equal(elevatorRisk([lift("a", { redundant: true })]).tone, "good");
  assert.match(elevatorRisk([lift("a")]).summary, /^1 elevator without a backup: one outage/);
  assert.match(elevatorRisk([lift("a", { certain: false })]).summary, /may be needed/);
  const risk = elevatorRisk([lift("ok", { redundant: true }), lift("one"), lift("out", { status: "out_of_service" })]);
  assert.deepEqual(risk.ordered.map((item) => item.equipment_id), ["out", "one", "ok"]);
  assert.match(risk.summary, /1 listed elevator out now/);
});

test("commute advice says what to do and never guesses beyond known times", () => {
  const trip = { lines: ["F", "4"] };
  const day = (state, extra = {}) => ({ state, suggested: trip, extra_minutes: 0, ...extra });
  assert.equal(advice(day("normal"), "arrive"), "Your usual trip works.");
  assert.equal(advice(day("slower", { extra_minutes: 12 }), "arrive"), "Take F → 4 and leave 12 min earlier.");
  assert.equal(advice(day("slower", { extra_minutes: 12 }), "depart"), "Take F → 4 and arrive 12 min later.");
  assert.match(advice(day("changed", { usual_lines_extra_minutes: 9 }), "arrive"), /usual lines costs 9 min/);
  assert.match(advice(day("changed", { usual_lines_extra_minutes: null }), "arrive"), /do not connect/);
  assert.doesNotMatch(advice(day("planned_work", { extra_minutes: null }), "arrive"), /\d+ min/);
  assert.deepEqual(
    summarize([
      { state: "slower", computed: true },
      { state: "normal", computed: true },
      { state: "planned_work", computed: false },
    ]),
    { affected: 1, computed: 2, listed: 1 },
  );
});

test("calendar labels are English New York days", () => {
  const now = new Date("2026-12-01T04:50:00Z");
  assert.equal(calendarDayLabel("2026-11-30", now), "Today, Mon, Nov 30");
  assert.equal(calendarDayLabel("2026-12-05", now), "Sat, Dec 5");
  assert.equal(clockOptions().length, 96);
  assert.deepEqual(clockOptions()[0], { value: "00:00", label: "12:00 AM" });
  assert.deepEqual(clockOptions()[50], { value: "12:30", label: "12:30 PM" });
});
