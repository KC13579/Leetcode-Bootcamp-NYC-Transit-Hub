# NYC Transit Hub API Reference

API version: 0.2.0 · Document date: November 30, 2026 · Code baseline: branch `KC`, commit `b9c6e91` plus the changes in `docs/IMPROVEMENT_PLAN.md`.

This reference documents all 23 HTTP operations in the current controllers, services, request/response models, and generated OpenAPI specification. JSON examples illustrate structure only: alerts, durations, equipment states, and coordinates are not live observations. Replace example place IDs, alert IDs, trip IDs, and FCM tokens with actual values. Fixed example timestamps are for reading; use valid timezone-aware timestamps in real requests.

## 1. Conventions

| Item | Convention |
| --- | --- |
| Local server | `http://localhost:8000` |
| API prefix | `/api` |
| Interactive Swagger documentation | `http://localhost:8000/docs` |
| ReDoc | `http://localhost:8000/redoc` |
| Runtime OpenAPI specification | `http://localhost:8000/openapi.json` |
| Request bodies | JSON; send `Content-Type: application/json` when a body is present |
| Responses | JSON, except HTTP 204, which has no body; do not call `response.json()` for 204 |
| Timestamps | ISO 8601; request timestamps must include a timezone, such as `2026-11-10T10:00:00-05:00` or `2026-11-10T15:00:00Z` |
| Durations | `duration_seconds` is in seconds; `minutes_away` is in minutes |
| Collections | Usually a plain array, with no shared `code/message/data` wrapper; trip planning returns `{ "routes": [...] }` and maps return `{ "lines": [...] }` |
| CORS | The default allowed frontend origin is `http://localhost:5173`; configure other origins through backend `ALLOWED_ORIGINS` |

URL-encode path parameters and query values. For example, `mta-complex:447` can be encoded as `mta-complex%3A447`. The curl examples below target macOS/Linux terminals.

### 1.1 Identifiers and directions

- `station_id`: an application station-complex ID in the form `mta-complex:<complex_id>`, obtained from the station API; for example, `mta-complex:447`.
- `stop_id`: an MTA/GTFS stop or platform identifier. Station `stop_ids` typically contain base IDs such as `701`; realtime feeds may use directional IDs such as `701N` and `701S`. Public station endpoints require the canonical station ID rather than these stop IDs.
- `route_id` / `route`: a line identifier such as `7`, `A`, or `SIR`. Favorites, subscriptions, and reroutes support these canonical values: `1, 2, 3, 4, 5, 6, 7, A, C, E, B, D, F, M, G, J, Z, L, N, R, W, Q, S, SIR`. Those endpoints normalize `GS/FS/H` to `S`, `SI/SS` to `SIR`, and the express variants `6X/7X/FX` to `6/7/F`. Do not assume every endpoint applies the same alias rules.
- Arrivals use `Northbound` / `Southbound`. Reroutes use the strings `0` / `1`. Alerts expose `direction_ids`. A planned trip segment usually contains Google headsign text, such as `Manhattan`, in `direction`; do not treat that text as a GTFS direction number.
- `null` means unknown or unavailable. An empty array means no entries. Neither should automatically be displayed as normal operation.

### 1.2 Authentication

All `/api/me/...` endpoints require this header. Other endpoints do not require a logged-in user.

```http
Authorization: Bearer <Firebase ID Token>
```

The frontend signs in through Firebase Authentication, obtains an ID Token, and sends it with requests. The backend verifies the signature, expiry, and revocation state, then derives the trusted user ID from the token. The current backend has no traditional `/login`, `/register`, or `/logout` endpoint, and no endpoint accepts an arbitrary user_id to access another user's data. An FCM registration token belongs in the device request body and cannot replace the Firebase ID Token in this header.

A missing or invalid token yields 401. APIError-based 401 responses include `WWW-Authenticate: Bearer`. If a Bearer token is supplied while Firebase is not configured, the request may instead fail with 503; that is a configuration failure, not evidence of an incorrect password.

### 1.3 Dependencies and current integration scope

| Feature | Dependency and configuration |
| --- | --- |
| Stations, arrivals, maps, alerts, status, accessibility, reroutes | Configured public MTA sources; no Google/Firebase credentials required |
| Real trip planning and place search | Backend `GOOGLE_MAPS_API_KEY` and access to the corresponding Google APIs |
| Favorites, subscriptions, device registration | Firebase project, backend credentials, Authentication, and Firestore |
| Automated notifications | FCM, a registered device, an enabled subscription, and `NOTIFICATIONS_ENABLED=true` to start the worker; disabled by default |

In the most recent runtime check, public data endpoints responded successfully; Google and Firebase were not configured. The frontend plans with `/trips/itineraries`, then calls `/trips/impacts` for each option. `/trips/plan` (Google) is used only for a place without coordinates. Push notifications have no frontend yet.

## 2. Endpoint overview

| Method | Full path | Purpose | User authentication |
| --- | --- | --- | --- |
| GET | `/api/health` | Health check | None |
| GET | `/api/stations` | Search stations | None |
| GET | `/api/stations/{station_id}` | Get station details | None |
| GET | `/api/stations/{station_id}/arrivals` | Get upcoming arrivals | None |
| GET | `/api/stations/{station_id}/accessibility` | Get station accessibility and equipment | None |
| GET | `/api/alerts` | Get service alerts | None |
| GET | `/api/status` | Get service status by line | None |
| GET | `/api/map/lines` | Get map line geometry | None |
| POST | `/api/trips/plan` | Plan a transit trip | None |
| POST | `/api/trips/impacts` | Analyze trip impacts | None |
| GET | `/api/places/autocomplete` | Autocomplete places | None |
| GET | `/api/places/{place_id}` | Get place details | None |
| GET | `/api/routes/{route_id}/reroutes` | Get reroute and stopping-pattern evidence | None |
| GET | `/api/me/favorites` | List current-user favorites | Firebase |
| PUT | `/api/me/favorites/{kind}/{target_id}` | Save a favorite | Firebase |
| DELETE | `/api/me/favorites/{kind}/{target_id}` | Delete a favorite | Firebase |
| PUT | `/api/me/subscriptions/devices/register` | Register a device for push notifications | Firebase |
| POST | `/api/me/subscriptions/devices/remove` | Remove a device registration | Firebase |
| GET | `/api/me/subscriptions` | List current-user subscriptions | Firebase |
| PUT | `/api/me/subscriptions/{kind}/{target_id}` | Save notification preferences | Firebase |
| DELETE | `/api/me/subscriptions/{kind}/{target_id}` | Delete a subscription | Firebase |

## 3. Endpoint details

Endpoint-specific errors are listed below. See section 5 for shared error formats and upstream failures.

### 3.1 Health check

`GET /api/health`

Dependencies: None. Authentication: None.

Checks application liveness only. It does not verify MTA, Google, or Firebase readiness.

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/health'
```

Success: HTTP 200, `object`. Example response:

```json
{
  "status": "ok"
}
```

### 3.2 Search stations

`GET /api/stations`

Dependencies: MTA. Authentication: None.

Performs a case-insensitive substring search against station names and route text, after trimming whitespace. Results are sorted by station name. An empty query returns the first limit stations. There is no pagination offset or total-count field.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `query` | query | No | `string` | Default: "" |
| `limit` | query | No | `integer` | Minimum: 1; Maximum: 500; Default: 100 |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/stations?query=Flushing&limit=10'
```

Success: HTTP 200, `array<Station>`. Example response:

```json
[
  {
    "id": "mta-complex:447",
    "name": "Flushing-Main St",
    "latitude": 40.7596,
    "longitude": -73.83,
    "routes": [
      "7"
    ],
    "borough": "Q",
    "stop_ids": [
      "701"
    ],
    "north_direction_label": "Flushing",
    "south_direction_label": "Manhattan",
    "ada_status": "full"
  }
]
```

### 3.3 Get station details

`GET /api/stations/{station_id}`

Dependencies: MTA. Authentication: None.

Accepts a canonical application station ID such as mta-complex:447. Base or directional stop IDs such as 701 or 701N are not automatically accepted as station_id.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `station_id` | path | Yes | `string` | - |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/stations/mta-complex%3A447'
```

Success: HTTP 200, `Station`. Example response:

```json
{
  "id": "mta-complex:447",
  "name": "Flushing-Main St",
  "latitude": 40.7596,
  "longitude": -73.83,
  "routes": [
    "7"
  ],
  "borough": "Q",
  "stop_ids": [
    "701"
  ],
  "north_direction_label": "Flushing",
  "south_direction_label": "Manhattan",
  "ada_status": "full"
}
```

Endpoint-specific errors:

- 404: Station not found

### 3.4 Get upcoming arrivals

`GET /api/stations/{station_id}/arrivals`

Dependencies: MTA. Authentication: None.

Returns deduplicated arrivals within the next two hours, ordered by arrival_time. minutes_away is rounded up. direction is Northbound or Southbound. destination is a station direction label and may be null; it is not guaranteed to be the exact terminal of that train. All realtime feeds are read, so late-night and rerouted lines appear; only a failure of a feed for the station's own daytime lines fails the request. Express variants use the base line with express=true. Returns [] when no records match.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `station_id` | path | Yes | `string` | - |
| `limit` | query | No | `integer` | Minimum: 1; Maximum: 100; Default: 20 |
| `per_route` | query | No | `integer / null` | Minimum: 1; Maximum: 20; keeps this many arrivals per line, direction and destination before limit applies |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/stations/mta-complex%3A447/arrivals?limit=20'
```

Success: HTTP 200, `array<Arrival>`. Example response:

```json
[
  {
    "route": "7",
    "direction": "Southbound",
    "destination": "Manhattan",
    "arrival_time": "2026-11-10T15:05:00Z",
    "minutes_away": 5,
    "trip_id": "example-trip-7",
    "express": false
  }
]
```

Endpoint-specific errors:

- 404: Station not found

### 3.5 Get station accessibility and equipment

`GET /api/stations/{station_id}/accessibility`

Dependencies: MTA. Authentication: None.

accessible describes static ADA design: full maps to true, none to false, and partial/unknown to null. Equipment absent from the outage feed has unknown live status; absence does not establish normal operation. equipment_status_complete is currently false. updated_at is the time this result was assembled, not necessarily the upstream publication time.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `station_id` | path | Yes | `string` | - |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/stations/mta-complex%3A447/accessibility'
```

Success: HTTP 200, `StationAccessibility`. Example response:

```json
{
  "station_id": "mta-complex:447",
  "accessible": true,
  "equipment": [
    {
      "equipment_id": "example-elevator",
      "kind": "elevator",
      "status": "out_of_service",
      "location": "Example station entrance",
      "reason": "Maintenance",
      "expected_restore_at": null,
      "outage_start": "2026-11-10T14:00:00Z",
      "upcoming": false,
      "alternative_route": null
    }
  ],
  "updated_at": "2026-11-10T15:00:00Z",
  "equipment_status_complete": false,
  "note": "Equipment absent from the outage feed has unknown live status; ADA status describes station design, not a guaranteed step-free path."
}
```

Endpoint-specific errors:

- 404: Station not found

### 3.6 Get service alerts

`GET /api/alerts`

Dependencies: MTA. Authentication: None.

Returns currently active alerts. route and station_id filters are applied together when both are supplied. Global alerts without a route restriction may remain in the result. A station filter includes station-specific alerts and relevant line-wide alerts for that station. This HTTP endpoint does not expose at or window_end; those time-window arguments are internal service features. route is uppercased and aliases are normalized, but it is not validated against the supported catalog. MTA leaves the standard effect and cause unset in practice; disruption_type comes from alert_type, read from the Mercury extension, with title wording only as a fallback for untyped alerts.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `route` | query | No | `string / null` | - |
| `station_id` | query | No | `string / null` | - |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/alerts?route=7'
```

Success: HTTP 200, `array<ServiceAlert>`. Example response:

```json
[
  {
    "id": "example-alert-7",
    "title": "7 service change",
    "description": "Example service notice.",
    "routes": [
      "7"
    ],
    "station_ids": [],
    "effect": "MODIFIED_SERVICE",
    "starts_at": "2026-11-10T00:00:00Z",
    "ends_at": null,
    "cause": "CONSTRUCTION",
    "direction_ids": [],
    "disruption_type": "service_change",
    "updated_at": "2026-11-10T00:01:00Z",
    "is_stale": false,
    "scope": "line"
  }
]
```

Endpoint-specific errors:

- 404: station_id refers to an unknown station

### 3.7 Get service status by line

`GET /api/status`

Dependencies: MTA. Authentication: None.

Aggregates alerts for 24 canonical lines. Status priority is Suspended, Part Suspended, Rerouted, Delays, then Service Change. Notices that do not change train service, such as a closed entrance, leave Good Service but still appear in alerts. A fresh feed with no applicable alerts yields Good Service. A missing or stale source timestamp yields Unknown even if the alert list is empty. This endpoint does not provide a numeric delay estimate.

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/status'
```

Success: HTTP 200, `array<ServiceStatus>`. Example response:

```json
[
  {
    "route": "7",
    "status": "Service Change",
    "alert_count": 1,
    "alerts": [
      {
        "id": "example-alert-7",
        "title": "7 service change",
        "description": "Example service notice.",
        "routes": [
          "7"
        ],
        "station_ids": [],
        "effect": "MODIFIED_SERVICE",
        "starts_at": "2026-11-10T00:00:00Z",
        "ends_at": null,
        "cause": "CONSTRUCTION",
        "direction_ids": [],
        "disruption_type": "service_change",
        "updated_at": "2026-11-10T00:01:00Z",
        "is_stale": false,
        "scope": "line"
      }
    ],
    "updated_at": "2026-11-10T00:01:00Z",
    "data_status": "fresh"
  }
]
```

### 3.8 Get map line geometry

`GET /api/map/lines`

Dependencies: MTA static GTFS. Authentication: None.

Returns static line shapes; one route may have multiple entries. Each coordinates point is [latitude, longitude], suitable for Leaflet. This is not GeoJSON coordinate order. Shapes are not live train positions and do not guarantee a complete current reroute path.

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/map/lines'
```

Success: HTTP 200, `MapNetwork`. Example response:

```json
{
  "lines": [
    {
      "id": "7:example-shape",
      "route": "7",
      "color": "#B933AD",
      "coordinates": [
        [
          40.7596,
          -73.83
        ],
        [
          40.757,
          -73.84
        ]
      ]
    }
  ]
}
```

### 3.9 Plan a transit trip

`POST /api/trips/plan`

Dependencies: MTA station catalog and Google Routes. Authentication: None.

Each of origin and destination must use exactly one location representation: station_id, place_id, or a complete latitude/longitude pair. Different representations may be used for the two endpoints. Station IDs are resolved to coordinates first. Identical resolved endpoints are rejected. Supply at most one of departure_time and arrival_time; when both are omitted, neither time is sent to Google. Supplied timestamps must include a timezone and fall within the previous 7 days or next 100 days relative to request time. The number of alternatives is not fixed; no route yields routes=[]. Segment station IDs are filled only when matching is unambiguous, otherwise null. Responses do not include alerts, fares, walking distance, or complete intermediate-stop lists.

Required request body: `TripPlanRequest`. See section 4 for all fields.

Example request:

```bash
curl -i -X POST 'http://localhost:8000/api/trips/plan' \
  -H 'Content-Type: application/json' \
  --data '{"origin":{"station_id":"mta-complex:447"},"destination":{"station_id":"mta-complex:611"}}'
```

Success: HTTP 200, `TripPlanResponse`. Example response:

```json
{
  "routes": [
    {
      "duration_seconds": 1800,
      "transfer_count": 0,
      "segments": [
        {
          "mode": "subway",
          "duration_seconds": 1800,
          "departure_time": "2026-11-10T15:00:00Z",
          "arrival_time": "2026-11-10T15:30:00Z",
          "direction": "Manhattan",
          "boarding_stop_name": "Flushing-Main St",
          "alighting_stop_name": "Times Sq-42 St",
          "route_id": "7",
          "boarding_station_id": "mta-complex:447",
          "alighting_station_id": "mta-complex:611",
          "polyline": null
        }
      ],
      "polyline": null
    }
  ]
}
```

Endpoint-specific errors:

- 404: Station or upstream place not found
- 422: Conflicting location representations, incomplete coordinates, invalid time, or identical endpoints
- 503: GOOGLE_MAPS_API_KEY is missing or Google quota is unavailable

### 3.10 Analyze trip impacts

`POST /api/trips/impacts`

Dependencies: MTA; this endpoint does not call Google. Authentication: None.

Submit one route from the planning response together with departure_time. Alerts are matched to transit segments using line, time overlap, known boarding/alighting stations, and comparable directions; walking segments are skipped. segment_index is a zero-based index into route.segments. Multiple impacts can reference the same segment. scope=segment indicates a known endpoint match; line indicates line-wide impact; unknown indicates uncertain intermediate-stop overlap or scope. Stale alerts are retained with an unverified/stale description. Results do not quantify additional delay.

Required request body: `TripImpactRequest`. See section 4 for all fields.

Example request:

```bash
curl -i -X POST 'http://localhost:8000/api/trips/impacts' \
  -H 'Content-Type: application/json' \
  --data '{"route":{"duration_seconds":1800,"transfer_count":0,"segments":[{"mode":"subway","duration_seconds":1800,"departure_time":"2026-11-10T15:00:00Z","arrival_time":"2026-11-10T15:30:00Z","direction":"Manhattan","boarding_stop_name":"Flushing-Main St","alighting_stop_name":"Times Sq-42 St","route_id":"7","boarding_station_id":"mta-complex:447","alighting_station_id":"mta-complex:611","polyline":null}],"polyline":null},"departure_time":"2026-11-10T15:00:00Z"}'
```

Success: HTTP 200, `array<TripImpact>`. Example response:

```json
[
  {
    "segment_index": 0,
    "alert_ids": [
      "example-alert-7"
    ],
    "description": "7 service change",
    "scope": "line"
  }
]
```

Endpoint-specific errors:

- 422: Missing route/departure_time or invalid model fields

### 3.11 Autocomplete places

`GET /api/places/autocomplete`

Dependencies: Google Places. Authentication: None.

After trimming whitespace, query must contain 1-200 characters. Search is biased toward an approximately 50 km area around NYC, restricted to the US region, and uses English. session_token is an optional Places session identifier. Reuse it for one search session and the selected place details; use a new value for a new session. Returns [] when no suggestions match.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `query` | query | Yes | `string` | Minimum characters: 1 |
| `session_token` | query | No | `string / null` | - |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/places/autocomplete?query=Times%20Square&session_token=example-session'
```

Success: HTTP 200, `array<PlaceSuggestion>`. Example response:

```json
[
  {
    "place_id": "example-google-place-id",
    "name": "Example place",
    "address": "New York, NY, USA"
  }
]
```

Endpoint-specific errors:

- 422: query is missing, blank, or longer than 200 characters
- 503: Google is not configured or quota is unavailable

### 3.12 Get place details

`GET /api/places/{place_id}`

Dependencies: Google Places. Authentication: None.

Use a place_id returned by autocomplete. The service rejects blank IDs and IDs longer than 300 characters. Returns a display name, address, and coordinates suitable for trip planning.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `place_id` | path | Yes | `string` | - |
| `session_token` | query | No | `string / null` | - |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/places/example-google-place-id?session_token=example-session'
```

Success: HTTP 200, `PlaceDetails`. Example response:

```json
{
  "place_id": "example-google-place-id",
  "name": "Example place",
  "address": "New York, NY, USA",
  "latitude": 40.758,
  "longitude": -73.9855
}
```

Endpoint-specific errors:

- 404: Place not found.
- 422: Invalid place_id
- 502: Upstream place has no usable coordinates
- 503: Google is not configured or quota is unavailable

### 3.13 Get reroute and stopping-pattern evidence

`GET /api/routes/{route_id}/reroutes`

Dependencies: MTA realtime updates, static schedules, and alerts. Authentication: None.

route_id is uppercased and supported aliases are normalized. Omit direction or supply the string 0 (northbound) or 1 (southbound). Evidence retains individual trip_id values. Each trip is compared with its own schedule for that service day (basis=trip), otherwise with its line's usual patterns that day (basis=pattern); trips with no single clear answer are returned with basis=none and evidence_status=unknown. Skips are inferred only between the first and last scheduled stations still listed, so served stops and a missing tail are never reported. Explicit SKIPPED updates are also used. Planned work is often already in the published schedule and then appears only in alerts. null means unknown; [] may mean a known empty list, such as a canceled trip. The current service emits only partial or unknown, although the model also permits confirmed. Returns [] when there is no relevant change evidence; alert-only evidence may produce an unknown entry.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `route_id` | path | Yes | `string` | - |
| `direction` | query | No | `string / null` | - |

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/routes/7/reroutes?direction=1'
```

Success: HTTP 200, `array<ReroutePattern>`. Example response:

```json
[
  {
    "route_id": "7",
    "trip_id": null,
    "direction": "1",
    "updated_at": null,
    "expected_station_ids": null,
    "skipped_station_ids": null,
    "added_station_ids": null,
    "alert_ids": [
      "example-alert-7"
    ],
    "evidence_status": "unknown",
    "basis": "none"
  }
]
```

Endpoint-specific errors:

- 404: Subway route not found.
- 422: Direction must be 0 (northbound) or 1 (southbound).

### 3.14 List current-user favorites

`GET /api/me/favorites`

Dependencies: Firebase Authentication and Firestore. Authentication: Firebase Bearer ID Token.

The verified Firebase ID Token determines the user; no user_id is accepted. Returns only that user's favorites, or [] if none exist. Favorites and notification subscriptions are independent.

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/me/favorites' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN"
```

Success: HTTP 200, `array<Favorite>`. Example response:

```json
[
  {
    "kind": "route",
    "target_id": "7"
  }
]
```

### 3.15 Save a favorite

`PUT /api/me/favorites/{kind}/{target_id}`

Dependencies: Firebase Authentication and Firestore; station favorites also use the MTA catalog. Authentication: Firebase Bearer ID Token.

kind must be station or route. target_id is a canonical station ID or line ID. New favorites validate that the target exists. Route IDs are uppercased and supported aliases are normalized. No request body is needed. Repeated PUT requests for the same target do not create duplicate favorites. Success is HTTP 200.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `kind` | path | Yes | `enum(station, route)` | - |
| `target_id` | path | Yes | `string` | - |

Example request:

```bash
curl -i -X PUT 'http://localhost:8000/api/me/favorites/route/7' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN"
```

Success: HTTP 200, `Favorite`. Example response:

```json
{
  "kind": "route",
  "target_id": "7"
}
```

Endpoint-specific errors:

- 404: Station or route not found
- 422: kind is not station or route

### 3.16 Delete a favorite

`DELETE /api/me/favorites/{kind}/{target_id}`

Dependencies: Firebase Authentication and Firestore. Authentication: Firebase Bearer ID Token.

No request body is needed. Deletion is idempotent: a missing record also yields 204. The target is not required to remain in the upstream catalog.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `kind` | path | Yes | `enum(station, route)` | - |
| `target_id` | path | Yes | `string` | - |

Example request:

```bash
curl -i -X DELETE 'http://localhost:8000/api/me/favorites/route/7' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN"
```

Success: HTTP 204, with no response body.

Endpoint-specific errors:

- 422: kind is not station or route

### 3.17 Register a device for push notifications

`PUT /api/me/subscriptions/devices/register`

Dependencies: Firebase Authentication and Firestore. Authentication: Firebase Bearer ID Token.

Associates an FCM registration token with the authenticated user. token must contain 10-4096 characters. This is a device push token, not a Firebase ID Token. Successful registration does not send a notification immediately; an enabled subscription and running notification worker are also needed.

Required request body: `DeviceRegistration`. See section 4 for all fields.

Example request:

```bash
curl -i -X PUT 'http://localhost:8000/api/me/subscriptions/devices/register' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"token":"example-fcm-registration-token"}'
```

Success: HTTP 204, with no response body.

Endpoint-specific errors:

- 422: token is missing or violates the length constraint

### 3.18 Remove a device registration

`POST /api/me/subscriptions/devices/remove`

Dependencies: Firebase Authentication and Firestore. Authentication: Firebase Bearer ID Token.

Uses POST with a JSON request body. Removes the registration only if it belongs to the current user. Missing records and records owned by another user also yield 204 without disclosing ownership.

Required request body: `DeviceRegistration`. See section 4 for all fields.

Example request:

```bash
curl -i -X POST 'http://localhost:8000/api/me/subscriptions/devices/remove' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"token":"example-fcm-registration-token"}'
```

Success: HTTP 204, with no response body.

Endpoint-specific errors:

- 422: token is missing or violates the length constraint

### 3.19 List current-user subscriptions

`GET /api/me/subscriptions`

Dependencies: Firebase Authentication and Firestore. Authentication: Firebase Bearer ID Token.

Returns the current user's notification preferences, including records with enabled=false. Returns [] when no records exist.

Example request:

```bash
curl -i -X GET 'http://localhost:8000/api/me/subscriptions' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN"
```

Success: HTTP 200, `array<Subscription>`. Example response:

```json
[
  {
    "kind": "route",
    "target_id": "7",
    "enabled": true
  }
]
```

### 3.20 Save notification preferences

`PUT /api/me/subscriptions/{kind}/{target_id}`

Dependencies: Firebase Authentication and Firestore; station targets also use the MTA catalog. Authentication: Firebase Bearer ID Token.

kind and target_id follow the same rules as saving a favorite. The JSON body is required, but enabled is optional and defaults to true; sending {} enables the subscription. Repeated PUT requests update the same setting. enabled=false retains the subscription while disabling notifications.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `kind` | path | Yes | `enum(station, route)` | - |
| `target_id` | path | Yes | `string` | - |

Required request body: `SubscriptionSettings`. See section 4 for all fields.

Example request:

```bash
curl -i -X PUT 'http://localhost:8000/api/me/subscriptions/route/7' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"enabled":true}'
```

Success: HTTP 200, `Subscription`. Example response:

```json
{
  "kind": "route",
  "target_id": "7",
  "enabled": true
}
```

Endpoint-specific errors:

- 404: Station or route not found
- 422: Invalid kind, request body, or fields

### 3.21 Delete a subscription

`DELETE /api/me/subscriptions/{kind}/{target_id}`

Dependencies: Firebase Authentication and Firestore. Authentication: Firebase Bearer ID Token.

Idempotently deletes the current user's subscription. No request body is needed. It does not delete favorites or device registrations. Success is 204 with no JSON response body.

| Parameter | Location | Required | Type | Constraints/default |
| --- | --- | --- | --- | --- |
| `kind` | path | Yes | `enum(station, route)` | - |
| `target_id` | path | Yes | `string` | - |

Example request:

```bash
curl -i -X DELETE 'http://localhost:8000/api/me/subscriptions/route/7' \
  -H "Authorization: Bearer $FIREBASE_ID_TOKEN"
```

Success: HTTP 204, with no response body.

Endpoint-specific errors:

- 422: kind is not station or route

### 3.22 Plan with the route engine

`POST /api/trips/itineraries`

Dependencies: MTA schedules, realtime feeds and, for step-free trips, equipment feeds. Google only when a place_id is supplied. Authentication: None.

Body: `origin` and `destination` (as in 3.9), optional `departure_time` or `arrival_time`, `avoid_routes` (up to 10 lines), and `step_free`. Trips can be planned for the next 60 days. Live predictions are used for trips leaving within an hour or arriving within two.

Response: `itineraries` (each a TripRoute with `departure_time`, `arrival_time`, `lines`, `live`, and per-segment `stop_names`, `station_ids`, `path`, `wait_seconds`, `express`), `includes_planned_work`, `includes_live_data`, and a rider-facing `note`. An empty list is a valid answer; `note` explains it. Step-free itineraries add `elevators` and `single_points_of_failure`, the number of distinct elevators that certainly serve the trip and have no backup in MTA data. `status` is `out_of_service`, `planned_outage` (starts within 24 hours of the trip) or `no_reported_outage`, which does not mean working.

```bash
curl -s -X POST 'http://localhost:8000/api/trips/itineraries' -H 'Content-Type: application/json' -d '{"origin":{"station_id":"mta-complex:611"},"destination":{"station_id":"mta-complex:447"},"step_free":true}'
```

Errors: 404 unknown station; 422 same places, no station within walking distance, or an unsupported time; 502 unusable schedule.

### 3.23 Commute calendar

`POST /api/commutes/calendar`

Dependencies: MTA schedules and alerts. Authentication: None.

Body: `origin`, `destination`, exactly one of `arrive_by` / `depart_at` (`HH:MM`, New York), and `weekdays` (0 is Monday; default Monday to Friday).

Each matching day of the next 14 has a `state`: `normal`, `slower`, `changed` (other lines are better than staying on the usual ones), `no_route`, and, where `computed` is false, `planned_work` or `no_known_work`. `extra_minutes` is the earlier start (arrive_by) or later arrival (depart_at) against the `usual` trip, and is null when not computed. `usual_lines` is the same lines on that day. `alerts` lists service changes that touch the usual trip in its direction.

```bash
curl -s -X POST 'http://localhost:8000/api/commutes/calendar' -H 'Content-Type: application/json' -d '{"origin":{"station_id":"mta-complex:447"},"destination":{"station_id":"mta-complex:611"},"arrive_by":"09:00"}'
```

## 4. Data models

Types, required fields, defaults, and numeric constraints below come from the current application OpenAPI specification. In requests, an optional field may be omitted; explicit null is allowed only if null appears in its type. Responses normally include default-valued fields, including nulls. Cross-field rules, such as choosing exactly one location representation or mutually exclusive times, are described in the endpoint sections.

TripPlanRequest, TripImpactRequest, and TripSegment use timezone-aware datetime types for timestamp inputs. HTTPValidationError and ValidationError describe default FastAPI validation responses; actual detail entries may include input, ctx, and other error metadata.

### AccessibilityEquipment

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `equipment_id` | `string` | Yes | - | Equipment identifier |
| `kind` | `enum(elevator, escalator)` | Yes | - | elevator / escalator |
| `status` | `enum(operational, out_of_service, unknown)` | Yes | - | Model permits operational / out_of_service / unknown; current implementation emits only the latter two |
| `location` | `string / null` | No | - | Equipment location description |
| `reason` | `string / null` | No | - | Outage or maintenance reason |
| `expected_restore_at` | `string (date-time) / null` | No | - | Estimated restoration timestamp, or null |
| `outage_start` | `string (date-time) / null` | No | - | Outage or planned shutdown start timestamp |
| `upcoming` | `boolean` | No | Default: false | Whether the displayed outage event is in the future |
| `alternative_route` | `string / null` | No | - | Alternative access instructions, or null |

### Arrival

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `route` | `string` | Yes | - | Line identifier |
| `direction` | `string` | Yes | - | Northbound / Southbound |
| `destination` | `string / null` | No | - | Station direction label; not guaranteed to be the train terminal |
| `arrival_time` | `string (date-time)` | Yes | - | Predicted arrival timestamp |
| `minutes_away` | `integer` | Yes | - | Minutes from query time, rounded up |
| `trip_id` | `string` | Yes | - | Upstream trip identifier |
| `express` | `boolean` | No | Default: false | True for 6X, 7X, FX and SS trains |

### DeviceRegistration

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `token` | `string` | Yes | Minimum characters: 10; Maximum characters: 4096 | FCM registration token, not a Firebase ID Token |

### Favorite

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `kind` | `enum(station, route)` | Yes | - | Favorite target type |
| `target_id` | `string` | Yes | - | Canonical station ID or line identifier |

### HTTPValidationError

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `detail` | `array<ValidationError>` | No | - | FastAPI validation error list |

### LocationInput

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `station_id` | `string / null` | No | Minimum characters: 1 | Canonical station ID; mutually exclusive with other location representations |
| `place_id` | `string / null` | No | Minimum characters: 1 | Google Place ID; mutually exclusive with other location representations |
| `latitude` | `number / null` | No | Minimum: -90.0; Maximum: 90.0 | Latitude; longitude must also be supplied |
| `longitude` | `number / null` | No | Minimum: -180.0; Maximum: 180.0 | Longitude; latitude must also be supplied |

### MapLine

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `id` | `string` | Yes | - | Shape ID; a line may have multiple shapes |
| `route` | `string` | Yes | - | Display line identifier |
| `color` | `string` | Yes | - | Hex color string, such as #B933AD |
| `coordinates` | `array<[number, number]>` | Yes | - | Points in [latitude, longitude] order, not GeoJSON order |

### MapNetwork

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `lines` | `array<MapLine>` | Yes | - | Map shape entries |

### PlaceDetails

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `place_id` | `string` | Yes | - | Google Place ID |
| `name` | `string` | Yes | - | Display name |
| `address` | `string / null` | No | - | Formatted address, or null |
| `latitude` | `number` | Yes | - | Latitude |
| `longitude` | `number` | Yes | - | Longitude |

### PlaceSuggestion

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `place_id` | `string` | Yes | - | Google Place ID |
| `name` | `string` | Yes | - | Display name |
| `address` | `string / null` | No | - | Supplementary address text, or null |

### ReroutePattern

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `route_id` | `string` | Yes | - | Canonical line identifier |
| `trip_id` | `string / null` | No | - | Trip ID; may be null for alert-only evidence |
| `direction` | `string / null` | No | - | GTFS direction 0/1, or null |
| `updated_at` | `string (date-time) / null` | No | - | Realtime feed publication timestamp |
| `expected_station_ids` | `array<string> / null` | No | - | Listed future-stop evidence; may be incomplete or null |
| `skipped_station_ids` | `array<string> / null` | No | - | Stations skipped compared with the schedule, or by explicit skip/cancellation evidence; null if none or unknown |
| `added_station_ids` | `array<string> / null` | No | - | Added stations relative to the schedule; null if none or unavailable |
| `alert_ids` | `array<string>` | Yes | - | Related alert IDs |
| `evidence_status` | `enum(confirmed, partial, unknown)` | Yes | - | Current implementation emits partial / unknown; model also permits confirmed |
| `basis` | `enum(trip, pattern, none)` | No | Default: "none" | What the trip was compared with |

### ServiceAlert

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `id` | `string` | Yes | - | Alert identifier |
| `title` | `string` | Yes | - | Alert headline |
| `description` | `string / null` | No | - | Detailed notice |
| `routes` | `array<string>` | Yes | - | Related lines; an empty list may mean no route restriction |
| `station_ids` | `array<string>` | Yes | - | Resolved canonical station IDs |
| `effect` | `string` | Yes | - | Upstream GTFS effect name; a source-dependent string |
| `starts_at` | `string (date-time) / null` | No | - | Start of validity; null if unknown |
| `ends_at` | `string (date-time) / null` | No | - | End of validity; null if unknown or open-ended |
| `cause` | `string / null` | No | - | Upstream cause name |
| `direction_ids` | `array<string>` | No | - | GTFS direction ID strings; empty when unspecified or unrestricted |
| `disruption_type` | `string` | No | Default: "other" | suspension / part_suspension / reroute / delay / skip / service_change / other |
| `updated_at` | `string (date-time) / null` | No | - | Alert-feed publication timestamp |
| `is_stale` | `boolean` | No | Default: false | True when stale or timestamp freshness cannot be verified |
| `scope` | `string` | No | Default: "line" | line / station / unknown |
| `alert_type` | `string / null` | No | - | MTA alert type, such as "Planned - Stops Skipped" |
| `is_planned` | `boolean` | No | Default: false | True for planned work |

### ServiceStatus

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `route` | `string` | Yes | - | Line identifier |
| `status` | `string` | Yes | - | Suspended / Part Suspended / Rerouted / Delays / Service Change / Good Service / Unknown |
| `alert_count` | `integer` | Yes | - | Number of related alerts |
| `alerts` | `array<ServiceAlert>` | Yes | - | Related alerts |
| `updated_at` | `string (date-time) / null` | No | - | Alert-feed publication timestamp |
| `data_status` | `string` | No | Default: "unknown" | fresh / stale / unknown; missing or stale data cannot establish good service |

### Station

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `id` | `string` | Yes | - | Canonical station ID |
| `name` | `string` | Yes | - | Combined display name for the station complex |
| `latitude` | `number` | Yes | - | Station latitude, averaged across complex records |
| `longitude` | `number` | Yes | - | Station longitude, averaged across complex records |
| `routes` | `array<string>` | Yes | - | Lines serving this station |
| `borough` | `string` | Yes | - | Source borough code, such as Q, M, Bk, Bx, or SI |
| `stop_ids` | `array<string>` | Yes | - | Base GTFS stop IDs associated with this station |
| `north_direction_label` | `string / null` | No | - | Northbound display label |
| `south_direction_label` | `string / null` | No | - | Southbound display label |
| `ada_status` | `string` | No | Default: "unknown" | Static ADA design: full / partial / none / unknown |

### StationAccessibility

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `station_id` | `string` | Yes | - | Canonical station ID |
| `accessible` | `boolean / null` | No | - | Static ADA design; null for partial/unknown, not a live guarantee of a step-free path |
| `equipment` | `array<AccessibilityEquipment>` | Yes | - | Matched elevator/escalator entries |
| `updated_at` | `string (date-time) / null` | No | - | Time this result was assembled |
| `equipment_status_complete` | `boolean` | No | Default: false | Whether live equipment status is complete; currently false |
| `note` | `string / null` | No | - | Scope and uncertainty explanation |

### Subscription

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `kind` | `enum(station, route)` | Yes | - | Subscription target type |
| `target_id` | `string` | Yes | - | Canonical station ID or line identifier |
| `enabled` | `boolean` | Yes | - | True enables notifications; false disables them |

### SubscriptionSettings

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `enabled` | `boolean` | No | Default: true | Optional, default true; the request body itself is required |

### TripImpact

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `segment_index` | `integer` | Yes | Minimum: 0.0 | Zero-based segment index |
| `alert_ids` | `array<string>` | Yes | - | Related alert IDs |
| `description` | `string` | Yes | - | Impact description, possibly with uncertainty or freshness warnings |
| `scope` | `enum(segment, line, unknown)` | No | Default: "segment" | segment / line / unknown |

### TripImpactRequest

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `route` | `TripRoute` | Yes | - | One TripRoute object, not the entire {routes:[...]} response |
| `departure_time` | `string (date-time)` | Yes | - | Timezone-aware departure timestamp for impact analysis |

### TripPlanRequest

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `origin` | `LocationInput` | Yes | - | Starting location |
| `destination` | `LocationInput` | Yes | - | Destination location |
| `departure_time` | `string (date-time) / null` | No | - | Optional timezone-aware departure timestamp; mutually exclusive with arrival_time |
| `arrival_time` | `string (date-time) / null` | No | - | Optional timezone-aware arrival timestamp; mutually exclusive with departure_time |

### TripPlanResponse

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `routes` | `array<TripRoute>` | Yes | - | Candidate routes; [] when none are returned |

### TripRoute

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `duration_seconds` | `integer` | Yes | Minimum: 0.0 | Total duration in seconds |
| `transfer_count` | `integer` | Yes | Minimum: 0.0 | Number of non-walking segments minus one, with a minimum of zero |
| `segments` | `array<TripSegment>` | Yes | - | Ordered journey segments |
| `polyline` | `string / null` | No | - | Google encoded path, or null |

### TripSegment

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `mode` | `enum(walking, subway, bus, rail)` | Yes | - | Segment travel mode |
| `duration_seconds` | `integer` | Yes | Minimum: 0.0 | Segment duration in seconds |
| `departure_time` | `string (date-time) / null` | No | - | Segment departure timestamp, or null |
| `arrival_time` | `string (date-time) / null` | No | - | Segment arrival timestamp, or null |
| `direction` | `string / null` | No | - | Headsign/direction text; not necessarily GTFS 0 or 1 |
| `boarding_stop_name` | `string / null` | No | - | Boarding stop display name |
| `alighting_stop_name` | `string / null` | No | - | Alighting stop display name |
| `route_id` | `string / null` | No | - | Line identifier; usually null for walking |
| `boarding_station_id` | `string / null` | No | - | Unambiguously matched application boarding station ID, otherwise null |
| `alighting_station_id` | `string / null` | No | - | Unambiguously matched application alighting station ID, otherwise null |
| `polyline` | `string / null` | No | - | Encoded segment path, or null |

### ValidationError

| Field | Type | Required | Constraints/default | Description |
| --- | --- | --- | --- | --- |
| `loc` | `array<string / integer>` | Yes | - | Error location, such as ["body", "origin"] |
| `msg` | `string` | Yes | - | Error message |
| `type` | `string` | Yes | - | Validation error type identifier |
| `input` | `any` | No | - | Original input that triggered the error |
| `ctx` | `object` | No | - | Optional validation context |

## 5. Error handling

Domain errors, missing resources, and upstream failures typically use a detail string:

```json
{"detail": "Station not found"}
```

FastAPI field validation typically returns a detail array:

```json
{
  "detail": [
    {
      "type": "greater_than_equal",
      "loc": ["query", "limit"],
      "msg": "Input should be greater than or equal to 1",
      "input": "0",
      "ctx": {"ge": 1}
    }
  ]
}
```

Some service-level validation failures also return 422 with a detail string. Clients must handle both strings and arrays instead of assuming every error has the same field-level structure.

| HTTP | Meaning | Typical cases |
| --- | --- | --- |
| 200 | Success | Queries, trip analysis, saving favorites/subscriptions |
| 204 | Success without a response body | Deleting favorites/subscriptions; registering/removing a device |
| 401 | Authentication failed | Missing, invalid, expired, or revoked Firebase ID Token, or an unavailable user |
| 404 | Resource not found | Unknown station, supported subway line, or Google place |
| 422 | Parameter or business validation failed | Invalid limit, conflicting location fields, invalid time or kind, or Google rejecting supplied parameters |
| 429 | Too many requests | More than 20 trip plans or 120 place calls per minute from one client address |
| 502 | Upstream request failed or response was invalid | MTA unavailable/malformed data; Google rejecting a request or returning incomplete data |
| 503 | Dependency unconfigured or temporarily unavailable | Missing Google key, Google quota, Firebase configuration/credentials/authentication/Firestore failure |
| 504 | Upstream timeout | MTA or Google request timed out |

Representative error messages:

```json
{"detail":"A Firebase Bearer ID token is required."}
```

```json
{"detail":"Invalid or expired Firebase ID token."}
```

Some errors add a machine-readable `code`: `google_not_configured`, `google_quota` (both 503) and `rate_limited` (429).

```json
{"detail":"Google Maps is not configured. Set GOOGLE_MAPS_API_KEY.","code":"google_not_configured"}
```

```json
{"detail":"Firebase is not configured. Set FIREBASE_PROJECT_ID and application credentials."}
```

```json
{"detail":"The MTA data service timed out."}
```

Not every runtime business error is explicitly listed in the generated OpenAPI responses. Use the explanations here and the actual HTTP status. Unhandled server exceptions can still produce 500; a uniform JSON response is not guaranteed for every possible failure.

## 6. Suggested client workflows

### 6.1 Stations, arrivals, and maps

1. Load canonical IDs and coordinates using `GET /api/stations?limit=500`.
2. Draw static shapes from `GET /api/map/lines`, reading coordinates as `[latitude, longitude]`.
3. After selecting a station, request its arrivals and accessibility data. Filter alerts by station_id or route as needed.
4. Display is_stale, data_status, unknown, and null explicitly. Missing data does not establish an absence of delays or normal equipment operation.

### 6.2 Real trip planning

1. Use application station_id values for station selections. For ordinary places, use autocomplete and place details if needed.
2. Submit origin, destination, and optional time to `POST /api/trips/plan`.
3. Let the user select one returned route. Do not assume that exactly three alternatives are available.
4. Submit that single route object and a timezone-aware departure_time to `POST /api/trips/impacts` to obtain alert impacts.
5. Display uncertain station matching and impact scope. The route API does not promise numeric delay estimates, complete intermediate-stop lists, or fares.

The frontend follows this workflow.

### 6.3 Favorites and push notifications

1. Sign in through Firebase on the frontend and obtain an ID Token.
2. Use `/api/me/favorites` to manage favorites. Favoriting a target does not enable notifications.
3. Submit the device FCM registration token to devices/register. Continue to use the ID Token as the Bearer credential on every private request.
4. PUT the target subscription with `{"enabled":true}`.
5. The backend must have FCM configured and its notification worker enabled before it periodically checks and sends notifications. Saving a subscription does not imply immediate delivery. There is no public HTTP endpoint for forcing a send or querying delivery results.
6. PUT `{"enabled":false}` to disable a subscription, or DELETE it to remove the record. Call devices/remove when the device should no longer receive notifications.

## 7. Files and maintenance

- `NYC-Transit-Hub-API.md`: this English integration reference.
- `NYC-Transit-Hub-OpenAPI.json`: machine-readable specification exported from the current `app.openapi()`, suitable for tools that support OpenAPI import.
- Repository copy: `backend/API.md`. Update this reference and re-export OpenAPI when parameters or models change.
- Live Swagger/OpenAPI requires the backend to be running. The exported files can be read without starting the service.

Generating this reference reads routes and models only. It does not call Google/Firebase, create accounts or subscriptions, or send real notifications.
