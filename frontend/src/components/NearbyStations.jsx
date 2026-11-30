import { useCallback, useEffect, useState } from "react";

import { getStationArrivals } from "../api/client";
import { catchable, nearestStations } from "../utils/nearby";
import LineBadge from "./LineBadge";

const FAR_METERS = 5000;
const TRAINS_PER_STATION = 4;

function distanceLabel(meters) {
  const miles = meters / 1609.344;
  return miles < 0.1 ? `${Math.round(meters * 3.28084)} ft` : `${miles.toFixed(1)} mi`;
}

function NearbyCard({ item, onOpenStation }) {
  const { station, meters, walk } = item;
  const [arrivals, setArrivals] = useState({ status: "loading", data: [] });

  useEffect(() => {
    const controller = new AbortController();
    const load = () =>
      getStationArrivals(station.id, { signal: controller.signal })
        .then((data) => setArrivals({ status: "ready", data }))
        .catch((error) => {
          if (error.name !== "AbortError") setArrivals({ status: "error", data: [] });
        });
    load();
    const timer = setInterval(load, 30_000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [station.id]);

  const trains = catchable(arrivals.data, walk).slice(0, TRAINS_PER_STATION);

  return (
    <li className="nearby-card">
      <button type="button" className="saved-item" onClick={() => onOpenStation(station)}>
        <strong>{station.name}</strong>
        <span className="saved-item__lines">
          {station.routes.map((route) => (
            <LineBadge line={route} key={route} />
          ))}
        </span>
      </button>
      <p className="station-section__summary">
        {distanceLabel(meters)} away · about {walk} min walk
      </p>
      {arrivals.status === "loading" && <p className="station-section__message">Loading trains…</p>}
      {arrivals.status === "error" && (
        <p className="station-section__message station-section__message--error">
          Trains could not be loaded right now.
        </p>
      )}
      {arrivals.status === "ready" && trains.length === 0 && (
        <p className="station-section__message">No train you can reach is predicted yet.</p>
      )}
      {trains.length > 0 && (
        <ul className="nearby-trains">
          {trains.map((train) => (
            <li key={`${train.trip_id}-${train.arrival_time}`}>
              <LineBadge line={train.route} />
              <span>{train.destination || train.direction}</span>
              <strong>{train.minutes_away} min</strong>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

/** Closest stations to the rider and the trains they can still catch on foot. */
export default function NearbyStations({ stations, onBack, onOpenStation }) {
  const [state, setState] = useState({ status: "idle", position: null });

  const locate = useCallback(() => {
    if (!navigator.geolocation) {
      setState({ status: "unsupported", position: null });
      return;
    }
    setState({ status: "locating", position: null });
    navigator.geolocation.getCurrentPosition(
      ({ coords }) =>
        setState({ status: "ready", position: { latitude: coords.latitude, longitude: coords.longitude } }),
      (error) =>
        setState({ status: error.code === error.PERMISSION_DENIED ? "denied" : "error", position: null }),
      { timeout: 10_000, maximumAge: 60_000 },
    );
  }, []);

  const nearest = state.position ? nearestStations(state.position, stations) : [];
  const tooFar = nearest.length > 0 && nearest[0].meters > FAR_METERS;
  const problem = {
    unsupported: "This browser cannot share a location.",
    denied: "Location access is blocked. Allow it in your browser settings and try again.",
    error: "Your location could not be found. Please try again.",
  }[state.status];

  return (
    <section className="station-details" aria-labelledby="nearby-title">
      <div className="detail-actions">
        <button type="button" className="text-button" onClick={onBack}>
          <span aria-hidden="true">←</span> Back
        </button>
      </div>
      <div className="detail-hero">
        <span className="route-card__label">Near me</span>
        <h1 id="nearby-title">Nearby stations</h1>
        <p>The closest stations and the trains you can still catch on foot.</p>
      </div>
      <button
        type="button"
        className="button button--primary button--full"
        onClick={locate}
        disabled={state.status === "locating"}
      >
        {state.status === "locating" ? "Finding location…" : "Use my location"}
      </button>
      <p className="station-section__note">
        Your location stays in this browser. Walking times are estimates.
      </p>
      {problem && <p className="station-section__message station-section__message--error">{problem}</p>}
      {tooFar && <p className="station-section__message">You seem to be far from the NYC subway.</p>}
      {nearest.length > 0 && !tooFar && (
        <ul className="nearby-list">
          {nearest.map((item) => (
            <NearbyCard item={item} key={item.station.id} onOpenStation={onOpenStation} />
          ))}
        </ul>
      )}
    </section>
  );
}
