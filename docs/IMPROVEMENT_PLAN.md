# NYC Transit Hub Improvement Plan

Baseline: branch `KC`, commit `b9c6e91`, 2026-11-30. Follow this file while making changes; if a design changes, update it here first.

## 1. Project understanding

Help NYC subway riders answer: how do I get there, when is my train coming, is my route affected, what exactly changed, which stations are affected, what should I do instead, and how long will it take.
This is a 6-person, 9-week class project: **keep it simple and avoid unnecessary abstractions**.

```
React frontend -> Controller -> Service -> Repository -> sources (MTA / Google / Firebase)
```

### Conventions

1. Keep the layers: controllers handle HTTP only, business rules live in services, and upstream formats are parsed in sources and repositories.
2. The frontend never sees raw protobuf or GTFS structures.
3. Station IDs are always `mta-complex:<id>`. Line IDs are the canonical values in `SUBWAY_ROUTES`; aliases are defined only in `core/constants.py`.
4. **Say so when something is uncertain**: missing data does not mean normal service. Never invent delays, skipped stops or routes.
5. API changes are additive (new fields, new optional parameters); existing fields are not removed or changed.
6. Every backend function has an English docstring (enforced by a test).
7. No new runtime dependencies, no committed `.env`, no automatic commit or push.
8. The project is English-only: UI, code, comments and documents. Format dates with `utils/time.js`, never the browser locale or time zone, and avoid native controls or messages that follow the browser language.

### Facts confirmed with live data

| Fact | Affects |
|---|---|
| Effect and cause are UNKNOWN in 194/194 alerts; the type is field 3 of extension 1001 | Phase 2 |
| Realtime and static trip IDs never match exactly (0/797); the static ID after its first `_` starts with the realtime ID | Phase 2 |
| No stop update is marked SKIPPED (0/17696) | Skips must be inferred from the schedule |
| Realtime IDs may be truncated (`1..S`) and match several scheduled trips; some trips on construction days are not in the static schedule | Needs service-day filtering and a line-level fallback |
| 6X, 7X, FX and SS appear in realtime feeds | Phase 1 |
| Trains at 14 stations were outside their daytime lines' feeds | Phase 1 |

## 2. Phases and acceptance

### Phase 1: Correct wrong results
- [x] 1.1 Unify line aliases (6X/7X/FX/SS); add `express` to `Arrival`
- [x] 1.2 Read every feed for arrivals; a failed optional feed does not fail the request
- [x] 1.3 Use per-platform direction labels; add `per_route`; group by direction and destination
- [x] 1.4 Include the first and last walk in trip times
- [x] 1.5 Add a machine-readable error `code`; show demo routes only in development when the key is confirmed missing

Acceptance: no station misses trains in live data; 7X and similar no longer appear as separate lines.

### Phase 2: Core data
- [x] 2.1 Parse Mercury `alert_type` into disruption_type; add `alert_type` and `is_planned`; station notices do not affect line status; add Part Suspended
- [x] 2.2 Reroutes: prefix match with service day, then line patterns, then unknown; add `basis` (trip / pattern / none). A missing tail or a platform change within one complex is not a skip

Acceptance: live alerts are no longer all "other"; reroute results are spot-checked against MTA alerts; trains that cannot be compared are marked.

### Phase 3: Connect unfinished features
- [x] 3.1 Call `/trips/impacts` from the frontend and show the scope of each impact
- [x] 3.2 Suggest an unaffected option when the chosen trip is affected
- [x] 3.3 Choose a departure or arrival time
- [x] 3.4 Place-search session tokens (fetching details closes the session)
- [x] 3.5 Nearby stations in the main app: distance, walking time, catchable trains; remove the standalone nearby.html

### Phase 4: Engineering quality
- [x] 4.1 One MTAClient lock per URL; briefly serve expired copies on failure, with freshness based on the real download time
- [x] 4.2 Parse large files off the event loop
- [x] 4.3 Rate limit Google-backed endpoints per IP
- [x] 4.4 Recover from favorite sync errors; do not write account favorites to the device
- [x] 4.5 Fix the planning race; share one copy of alert data
- [x] 4.6 Move line colors to a shared file
- [x] 4.7 Frontend unit tests (`node --test`, no new dependency); GitHub Actions
- [x] 4.8 Update README, backend/README, PROJECT and API.md

### Out of scope for this round
- Push notification frontend: needs a real Firebase project and VAPID key, so it cannot be verified
- URL routing: touches the whole page stack and deserves its own change
- Major vite / firebase upgrades: breaking changes to evaluate separately

## 3. Checks for every phase

`pytest backend/tests`, frontend `npm test` and `npm run build`, and a probe of live MTA data.

## 4. Decisions and progress

All four phases are complete. Decisions and findings:

- **Planned work is often already in the schedule**: none of the 321 weekday Flushing-bound 7 trips stop at 52 St or 69 St, so a schedule comparison shows no difference. The reroute section now tells riders to check the alerts too. Blaming this only on failed matching was half right.
- An alert said downtown 1 trains skip 125 St while realtime data still listed the station. This is an upstream inconsistency and is not corrected.
- Trains that cannot be compared are returned with `basis=none`, so `test_reroute_input_validation_and_no_false_changes` now asserts that no skipped or added stations are claimed instead of an empty list.
- Shared alerts come from `/status`, which removes one poll.
- Two unplanned fixes: the map page's alert panel inherited `pointer-events: none`, and options with equal transfers were labeled "Fewer transfers".
- Rate limiting is in memory for one process. Behind a reverse proxy every caller shares one IP; configure trusted proxies if needed.
- `FEED_MAX_AGE_SECONDS` defaults to 180; expired alert copies last about 140 seconds (20 seconds of cache plus 120 of tolerance).
- Dates followed the browser language and could appear in Chinese. They are now always `en-US`; the native date picker and browser form messages were replaced.
- All times are New York time and name the zone (EST or EDT, switching automatically).
- Typing over a chosen station no longer clears the typed text.

Not verified: real Google and Firebase integration (no credentials); GitHub Actions has not run remotely.
