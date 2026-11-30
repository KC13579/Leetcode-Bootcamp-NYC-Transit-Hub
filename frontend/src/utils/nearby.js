const EARTH_METERS = 6_371_000;
// Streets are not straight lines, so walking covers more than the direct distance.
const STREET_FACTOR = 1.3;
const WALK_METERS_PER_MINUTE = 80;

export function distanceMeters(a, b) {
  const rad = (degrees) => (degrees * Math.PI) / 180;
  const h =
    Math.sin(rad(b.latitude - a.latitude) / 2) ** 2 +
    Math.cos(rad(a.latitude)) *
      Math.cos(rad(b.latitude)) *
      Math.sin(rad(b.longitude - a.longitude) / 2) ** 2;
  return 2 * EARTH_METERS * Math.asin(Math.min(1, Math.sqrt(h)));
}

export const walkMinutes = (meters) =>
  Math.max(1, Math.ceil((meters * STREET_FACTOR) / WALK_METERS_PER_MINUTE));

export function nearestStations(position, stations, count = 3) {
  return stations
    .map((station) => {
      const meters = distanceMeters(position, station);
      return { station, meters, walk: walkMinutes(meters) };
    })
    .sort((a, b) => a.meters - b.meters)
    .slice(0, count);
}

/** Trains that leave after the rider can reach the platform, soonest first. */
export const catchable = (arrivals, walk) =>
  arrivals.filter((item) => item.minutes_away >= walk);
