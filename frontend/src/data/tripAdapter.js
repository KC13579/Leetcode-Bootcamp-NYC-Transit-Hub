// Convert POST /api/trips/plan responses into the trip shape the UI renders.

const minutes = (seconds) => Math.max(1, Math.round(seconds / 60));

/** Decode a Google encoded polyline into [lat, lng] pairs. */
export function decodePolyline(encoded) {
  if (!encoded) return [];
  const points = [];
  let index = 0;
  let lat = 0;
  let lng = 0;
  while (index < encoded.length) {
    for (const axis of ["lat", "lng"]) {
      let result = 0;
      let shift = 0;
      let byte;
      do {
        byte = encoded.charCodeAt(index++) - 63;
        result |= (byte & 0x1f) << shift;
        shift += 5;
      } while (byte >= 0x20);
      const delta = result & 1 ? ~(result >> 1) : result >> 1;
      if (axis === "lat") lat += delta;
      else lng += delta;
    }
    points.push([lat / 1e5, lng / 1e5]);
  }
  return points;
}

function segmentToStep(segment, index, segments) {
  const duration = minutes(segment.duration_seconds);
  if (segment.mode === "walking") {
    const previous = segments[index - 1];
    const next = segments[index + 1];
    const isTransfer = previous && next && previous.mode !== "walking" && next.mode !== "walking";
    if (isTransfer) {
      return {
        type: "transfer",
        title: `Transfer at ${previous.alighting_stop_name || "station"}`,
        duration,
        waitDuration: 0,
      };
    }
    return {
      type: "walk",
      title: next?.boarding_stop_name || previous?.alighting_stop_name || "Walk",
      duration,
      distance: null,
      polyline: segment.polyline,
    };
  }
  return {
    type: "subway",
    mode: segment.mode,
    line: segment.route_id || segment.mode.toUpperCase(),
    title: `${segment.boarding_stop_name} to ${segment.alighting_stop_name}`,
    duration,
    stops: [segment.boarding_stop_name, segment.alighting_stop_name].filter(Boolean),
    direction: segment.direction || "your direction",
    boardingStationId: segment.boarding_station_id,
    alightingStationId: segment.alighting_station_id,
    polyline: segment.polyline,
  };
}

/**
 * Door-to-door times. Google only dates the transit legs, so the walk before the
 * first one and after the last one is added on.
 */
export function tripTimes(route, now = Date.now()) {
  const { segments } = route;
  const total = (items) => items.reduce((sum, item) => sum + item.duration_seconds, 0);
  const first = segments.findIndex((segment) => segment.departure_time);
  const last = segments.findLastIndex((segment) => segment.arrival_time);

  let departure = now;
  if (first !== -1) {
    departure = Date.parse(segments[first].departure_time) - total(segments.slice(0, first)) * 1000;
  }
  let arrival = departure + route.duration_seconds * 1000;
  if (last !== -1) {
    arrival = Date.parse(segments[last].arrival_time) + total(segments.slice(last + 1)) * 1000;
  }
  return {
    departureTime: new Date(departure).toISOString(),
    arrivalTime: new Date(arrival).toISOString(),
  };
}

export function adaptPlannedTrips(response, origin, destination) {
  const routes = response?.routes ?? [];
  const fastest = Math.min(...routes.map((route) => route.duration_seconds));
  const fewestTransfers = Math.min(...routes.map((route) => route.transfer_count));
  const fastestTransfers = Math.min(
    ...routes.filter((route) => route.duration_seconds === fastest).map((route) => route.transfer_count),
  );
  const now = Date.now();

  return routes.map((route, index) => {
    const segments = route.segments;
    const steps = segments.map((segment, i) => segmentToStep(segment, i, segments));
    const lines = Array.from(
      new Set(steps.filter((step) => step.type === "subway").map((step) => step.line)),
    );
    const walking = segments
      .filter((segment) => segment.mode === "walking")
      .reduce((total, segment) => total + segment.duration_seconds, 0);
    const { departureTime, arrivalTime } = tripTimes(route, now);

    let label = `Option ${index + 1}`;
    if (route.duration_seconds === fastest) label = "Fastest";
    else if (route.transfer_count === fewestTransfers && fewestTransfers < fastestTransfers) label = "Fewer transfers";

    return {
      id: `planned-${index}`,
      label,
      source: "google",
      duration: minutes(route.duration_seconds),
      departureTime,
      arrivalTime,
      lines,
      walking: Math.round(walking / 60),
      transfers: route.transfer_count,
      origin,
      destination,
      steps,
      route,
      path: decodePolyline(route.polyline),
    };
  });
}

function itineraryStep(segment, index, segments) {
  const step = segmentToStep(segment, index, segments);
  if (step.type === "transfer") step.waitDuration = Math.round(segment.wait_seconds / 60);
  if (step.type === "subway") {
    Object.assign(step, {
      stops: segment.stop_names,
      express: segment.express,
      live: segment.live,
      departureTime: segment.departure_time,
      arrivalTime: segment.arrival_time,
    });
  }
  return { ...step, path: segment.path };
}

/** Convert POST /api/trips/itineraries into the trip shape the UI renders. */
export function adaptItineraries(response, origin, destination) {
  const options = response?.itineraries ?? [];
  const fewest = Math.min(...options.map((item) => item.transfer_count));
  const fastest = Math.min(...options.map((item) => item.duration_seconds));
  const weakest = options.map((item) => item.single_points_of_failure);
  const sturdiest = Math.min(...weakest.map((count) => count ?? Infinity));

  return options.map((item, index) => {
    let label = `Option ${index + 1}`;
    if (item.duration_seconds === fastest) label = "Fastest";
    else if (index === 0) label = "Best match";
    else if (item.transfer_count === fewest && options[0].transfer_count > fewest) label = "Fewer transfers";
    else if (item.single_points_of_failure === sturdiest && weakest[0] > sturdiest) label = "Fewer single elevators";
    const walking = item.segments
      .filter((segment) => segment.mode === "walking")
      .reduce((total, segment) => total + segment.duration_seconds, 0);
    return {
      id: `itinerary-${index}`,
      label,
      source: "engine",
      duration: minutes(item.duration_seconds),
      departureTime: item.departure_time,
      arrivalTime: item.arrival_time,
      lines: Array.from(new Set(item.lines)),
      walking: Math.round(walking / 60),
      transfers: item.transfer_count,
      live: item.live,
      includesPlannedWork: response.includes_planned_work,
      elevators: item.elevators,
      singlePoints: item.single_points_of_failure,
      origin,
      destination,
      steps: item.segments.map(itineraryStep),
      path: [],
      route: item,
    };
  });
}
