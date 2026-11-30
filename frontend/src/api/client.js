const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api";

async function request(path, { method = "GET", body, token, signal } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    const error = new Error(`HTTP ${response.status}`);
    error.status = response.status;
    try {
      const payload = await response.json();
      // Validation errors return a list; only plain sentences are shown to riders.
      if (typeof payload?.detail === "string") error.detail = payload.detail;
      error.code = payload?.code;
    } catch {
      // Error bodies are optional; the status code is enough to react to.
    }
    throw error;
  }
  // 204 responses have no body.
  return response.status === 204 ? null : response.json();
}

function fetchJson(path, { signal } = {}) {
  return request(path, { signal });
}

export function getStations() {
  return fetchJson("/stations?limit=500");
}

export function getMapNetwork() {
  return fetchJson("/map/lines");
}

export function getStation(stationId, options) {
  return fetchJson(`/stations/${encodeURIComponent(stationId)}`, options);
}

export function getStationArrivals(stationId, options) {
  return fetchJson(
    `/stations/${encodeURIComponent(stationId)}/arrivals?limit=100&per_route=3`,
    options,
  );
}

export function getStationAccessibility(stationId, options) {
  return fetchJson(
    `/stations/${encodeURIComponent(stationId)}/accessibility`,
    options,
  );
}

export function getServiceStatus(options) {
  return fetchJson("/status", options);
}

export function getAlerts({ stationId, route } = {}, options) {
  const params = new URLSearchParams();
  if (stationId) params.set("station_id", stationId);
  if (route) params.set("route", route);
  const query = params.toString();
  return fetchJson(`/alerts${query ? `?${query}` : ""}`, options);
}

export function getRouteReroutes(route, options) {
  return fetchJson(`/routes/${encodeURIComponent(route)}/reroutes`, options);
}

/** Plan a trip. `origin` / `destination` are { station_id } or { place_id }. */
export function planTrip(origin, destination, when = {}, options = {}) {
  const time = when.arrival_time
    ? { arrival_time: when.arrival_time }
    : { departure_time: when.departure_time ?? new Date().toISOString() };
  return request("/trips/plan", {
    method: "POST",
    body: { origin, destination, ...time },
    ...options,
  });
}

/** Plan with our own route engine. `origin` / `destination` as for planTrip, or coordinates. */
export function planItineraries(origin, destination, { avoidRoutes = [], stepFree = false, ...when } = {}) {
  return request("/trips/itineraries", {
    method: "POST",
    body: { origin, destination, avoid_routes: avoidRoutes, step_free: stepFree, ...when },
  });
}

/** How planned work affects one commute over the next two weeks. */
export function getCommuteCalendar(commute, options) {
  return request("/commutes/calendar", { method: "POST", body: commute, ...options });
}

/** Match one planned route's segments against current alerts. */
export function getTripImpacts(route, departureTime, options) {
  return request("/trips/impacts", {
    method: "POST",
    body: { route, departure_time: departureTime },
    ...options,
  });
}

export function getPlaceSuggestions(query, sessionToken, options) {
  const params = new URLSearchParams({ query, session_token: sessionToken });
  return fetchJson(`/places/autocomplete?${params}`, options);
}

/** Fetching the chosen place closes its autocomplete billing session. */
export function getPlace(placeId, sessionToken, options) {
  const params = new URLSearchParams({ session_token: sessionToken });
  return fetchJson(`/places/${encodeURIComponent(placeId)}?${params}`, options);
}

export function listFavorites(token) {
  return request("/me/favorites", { token });
}

export function saveFavorite(token, kind, targetId) {
  return request(
    `/me/favorites/${kind}/${encodeURIComponent(targetId)}`,
    { method: "PUT", token },
  );
}

export function deleteFavorite(token, kind, targetId) {
  return request(
    `/me/favorites/${kind}/${encodeURIComponent(targetId)}`,
    { method: "DELETE", token },
  );
}
