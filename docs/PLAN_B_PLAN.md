# Plan B: implementation plan

Positioning: Google Maps answers "what is fastest?". We answer **"will this trip work, and what do I do if it does not?"**
The conventions in `IMPROVEMENT_PLAN.md` still apply: layered backend, additive API, English only, New York time, no invented data, no new runtime dependencies.

Branch `KC`, from commit `7605fc9`, written 2026-11-30. Update this file first when a design changes.

## 1. Facts checked before designing

| Fact (2026-11-30) | Design consequence |
|---|---|
| `gtfs_supplemented.zip` lists dated service for the next seven days, including most planned work | The calendar can compute real delays by comparing it with the regular `gtfs_subway.zip` |
| 78,182 trips and 2.29M stop times, but only 6,335 distinct timing sequences; rows are grouped by trip | Store one copy of each sequence; stream the file |
| Beyond seven days only alerts describe planned work | Days 8-14 list matching planned work and claim no delay |
| `transfers.txt` covers every complex except South Ferry / Whitehall St; 33 stops have no self-transfer | Fill gaps with the 180 s default |
| Station list has ADA per direction; 8 stations are accessible in one direction only | Step-free rules work per platform and direction |
| The elevator feed has a `redundant` flag, served lines and free-text endpoints, but no pathway graph | Report dependencies from the flag; mark uncertain direction as "possible" |
| `rc78-7x78` publishes monthly availability per elevator | Show past availability; `thh2-syn7` is per borough only and is not used |

## 2. Feature 1: our own route engine

- `sources/mta/timetable.py`: parse GTFS into compact patterns; select services by date, plus after-midnight trips of the previous day.
- `service/raptor.py`: pure RAPTOR search over platforms. The same code on a time-reversed timetable answers "arrive by".
- `repository/TimetableRepository.py`: regular, supplemented and live timetables, cached and parsed off the event loop.
- Live overlay for trips leaving soon: realtime predictions replace scheduled times; trains that should already run but are absent are dropped; unscheduled trains are added.
- `service/ItineraryService.py`: resolve places, search, find alternatives by avoiding each line of the best trip, describe segments.
- `POST /api/trips/itineraries`: stations or coordinates; `departure_time` or `arrival_time`; `avoid_routes`; `step_free`.
- The frontend uses it for planning. Google stays for place search, and for planning only when a place has no coordinates. Invented demo routes are deleted.

Acceptance: station-to-station planning without a Google key; median search under 300 ms with a warm timetable; every ride in a result exists in the timetable; results agree with an independent exhaustive search in tests.

## 3. Feature 2: commute calendar

- `POST /api/commutes/calendar`: origin, destination, `arrive_by` or `depart_at` (HH:MM New York), weekdays, 14 days.
- Each day compares the usual trip (regular timetable) with the best trip that day, and with staying on the usual lines.
- Day states: `normal`, `slower`, `changed` (other lines, similar time), `no_route`, `planned_work` (listed only, beyond the supplemented timetable), `unknown`.
- Frontend: a Commute tab with saved commutes kept on the device, a 14-day view, and the suggested departure for each day.

Acceptance: delays are claimed only where the supplemented timetable covers the date; holidays use the right service; a day can be traced to the lines and alerts shown.

## 4. Feature 3: elevator dependency risk

- `service/ElevatorService.py`: which elevators each platform and direction depends on, redundancy, current outage, MTA's alternative route, past availability.
- Step-free search boards, changes and leaves only at accessible platforms with no known blocking outage.
- Each step-free itinerary lists its elevators and the number of single points of failure, so options can be compared.
- Elevators whose direction cannot be read from MTA's text are "possible", never silently dropped.
- "No reported outage" is never shown as "working".

Acceptance: known one-direction stations are respected; an outage of a non-redundant elevator removes that platform; an outage with backup does not.

## 5. Order and checks

1. [x] Timetable and RAPTOR, with tests against brute force
2. [x] Itinerary API, live overlay, frontend planning
3. [x] Elevator dependencies and step-free search
4. [x] Commute calendar API and tab
5. [x] Live-data evaluation, browser run, documents

After every step: backend tests, frontend tests and build, live MTA probe.

## 6. Not in this round

Missed-transfer confidence and the outage simulator (features 4 and 5), account sync of commutes (needs Firebase), buses and commuter rail, turn-by-turn walking.

## 7. Decisions and results

All five steps are done. Measured on 2026-11-30 with live MTA data:

| Check | Result |
|---|---|
| Engine against an independent exhaustive search | 200 random networks agree, forward and arrive-by |
| One search on the real weekday timetable | median 1.5 ms |
| Complete live plan with alternatives | median 70 ms, 95th percentile 101 ms (100 random pairs outside Staten Island, all found a route) |
| Step-free plan | median 90 ms; 92 of 100 random fully accessible pairs found a route |
| Realtime trains matched to a scheduled trip | 800 of 854 (94%) |
| Two-week calendar | about 0.1 s |
| Calendar days computed as affected, 120 random commutes | 147, of which 123 (84%) also match an MTA alert |
| Step-free first options with at least one single point of failure | 89 of 92; 17 had an alternative with fewer |

Decisions:

- Platforms, not stations, are the network nodes, because accessibility differs by direction.
- Staying on one platform costs 60 s; other changes use MTA's published times with a 60 s floor.
- An extra train must save three minutes, and the calendar ignores shifts under five minutes as ordinary timetable rounding.
- The 24 affected days without a matching alert were not investigated one by one; some may be timetable differences rather than planned work. They are shown with no notice attached.
- Street elevators are not counted when changing trains. Elevators that lead to "the rest of the complex" are listed as possible instead of being dropped.
- A reported outage blocks a platform only if the elevator has no backup, or all its backups are out. Unclear direction counts as blocking for routing but not as a single point of failure.
- Redundancy is MTA's own flag. We have no pathway graph, so a listed elevator may not be needed by every rider.
- Elevator history is shown only with at least six published months and never delays a trip search.
- Invented demo routes were deleted; station-to-station planning needs no key.

Not verified: comparison of travel times with Google (no key), address search, and real journeys by riders who need step-free access. Shuttle buses, the Staten Island Ferry and other modes are not in the network, and the interface says so.
