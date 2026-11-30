import assert from "node:assert/strict";
import test from "node:test";

import { adaptPlannedTrips, tripTimes } from "../src/data/tripAdapter.js";
import { disruptionKind } from "../src/utils/alerts.js";
import { catchable, distanceMeters, nearestStations } from "../src/utils/nearby.js";
import {
  dateTimeLabel,
  dayOptions,
  newYorkDate,
  nextSlot,
  timeLabel,
  timeOptions,
  timeRangeLabel,
} from "../src/utils/time.js";
import { alertsFromStatus, suggestAlternative, tripNotices } from "../src/utils/trips.js";

const walk = (seconds) => ({ mode: "walking", duration_seconds: seconds });
const ride = (route_id = "A") => ({
  mode: "subway",
  route_id,
  duration_seconds: 1200,
  departure_time: "2026-11-30T15:05:00Z",
  arrival_time: "2026-11-30T15:25:00Z",
});
const route = (segments) => ({ duration_seconds: 1800, transfer_count: 0, segments });

test("trip times include the first and last walk", () => {
  assert.deepEqual(tripTimes(route([walk(300), ride(), walk(300)])), {
    departureTime: "2026-11-30T15:00:00.000Z",
    arrivalTime: "2026-11-30T15:30:00.000Z",
  });
});

test("walking-only trips start now and last their duration", () => {
  const times = tripTimes(route([walk(1800)]), Date.parse("2026-11-30T15:00:00Z"));
  assert.equal(times.arrivalTime, "2026-11-30T15:30:00.000Z");
});

test("an empty plan produces no trips", () => {
  assert.deepEqual(adaptPlannedTrips({ routes: [] }, {}, {}), []);
});

const alert = { id: "x", title: "Skips 1 St", routes: ["A"], disruption_type: "skip" };

test("alerts shared by several lines appear once", () => {
  assert.equal(alertsFromStatus([{ alerts: [alert] }, { alerts: [alert] }]).length, 1);
  assert.deepEqual(alertsFromStatus(null), []);
});

test("impact analysis replaces line matching, and its absence is marked unconfirmed", () => {
  const trip = { lines: ["A"], route: route([walk(60), ride()]) };
  assert.equal(tripNotices({ ...trip, impacts: null }, [alert])[0].scope, "unknown");
  assert.deepEqual(tripNotices({ ...trip, impacts: [] }, [alert]), []);
  const impacts = [{ segment_index: 1, alert_ids: ["x"], description: "d", scope: "segment" }];
  const [notice] = tripNotices({ ...trip, impacts }, [alert]);
  assert.deepEqual([notice.lines, notice.scope, notice.kind], [["A"], "segment", "skip"]);
});

test("an alternative is suggested only when it is confirmed clear", () => {
  const bad = { id: 1, duration: 10, impacts: [], notices: [{ kind: "delay" }] };
  const notice = { id: 2, duration: 20, impacts: [], notices: [{ kind: "other" }] };
  const unchecked = { id: 3, duration: 15, impacts: null, notices: [] };
  assert.equal(suggestAlternative(bad, [bad, unchecked, notice]).id, 2);
  assert.equal(suggestAlternative(bad, [bad, unchecked]), null);
  assert.equal(suggestAlternative(notice, [bad, notice]), null);
});

test("official alert types win over wording", () => {
  const item = { title: "Trains delayed", disruption_type: "other" };
  assert.equal(disruptionKind({ ...item, alert_type: "Station Notice" }), "other");
  assert.equal(disruptionKind(item), "delay");
});

test("nearby stations are sorted and unreachable trains removed", () => {
  const here = { latitude: 40.75, longitude: -73.99 };
  const far = { id: "far", latitude: 40.8, longitude: -73.99 };
  const near = { id: "near", latitude: 40.751, longitude: -73.99 };
  assert.deepEqual(nearestStations(here, [far, near]).map((n) => n.station.id), ["near", "far"]);
  assert.ok(Math.abs(distanceMeters(here, near) - 111) < 1);
  assert.deepEqual(catchable([{ minutes_away: 1 }, { minutes_away: 5 }], 3), [{ minutes_away: 5 }]);
});

const plain = (text) => text.replace(/\s/g, " ");

test("dates are English New York time and name the zone", () => {
  assert.equal(plain(timeLabel("2026-11-30T20:00:00Z")), "3:00 PM EST");
  assert.equal(plain(timeLabel("2026-07-01T19:00:00Z")), "3:00 PM EDT");
  assert.equal(plain(dateTimeLabel("2026-12-01T02:00:00Z")), "Mon, Nov 30, 9:00 PM EST");
  assert.equal(plain(timeRangeLabel("2026-11-30T20:00:00Z", "2026-11-30T20:30:00Z")), "3:00 PM – 3:30 PM EST");
});

test("chosen times are read as New York time in either season", () => {
  assert.equal(newYorkDate("2026-12-01", "09:00").toISOString(), "2026-12-01T14:00:00.000Z");
  assert.equal(newYorkDate("2026-07-01", "09:00").toISOString(), "2026-07-01T13:00:00.000Z");
  assert.equal(newYorkDate("2027-03-14", "03:00").toISOString(), "2027-03-14T07:00:00.000Z");
});

test("time choices skip the past, roll over midnight and respect clock changes", () => {
  const late = new Date("2026-12-01T04:50:00Z"); // 11:50 PM on Nov 30 in New York
  assert.deepEqual(nextSlot(late), { day: "2026-12-01", time: "00:00" });
  assert.deepEqual(dayOptions(late).slice(0, 3).map((day) => day.label), ["Today", "Tomorrow", "Wed, Dec 2"]);
  assert.deepEqual(timeOptions("2026-11-30", late), []);
  assert.equal(timeOptions("2026-12-01", late).length, 96);
  const spring = timeOptions("2027-03-14", late).map((option) => option.value);
  assert.equal(spring.length, 92);
  assert.ok(!spring.includes("02:30"));
});
