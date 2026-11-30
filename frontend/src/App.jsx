import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { getServiceStatus, getStations, getTripImpacts, planTrip } from "./api/client";
import BottomNav from "./components/BottomNav";
import LineDetails from "./components/LineDetails";
import NearbyStations from "./components/NearbyStations";
import RouteOptions from "./components/RouteOptions";
import SavedPanel from "./components/SavedPanel";
import ServiceAlerts from "./components/ServiceAlerts";
import ServiceStatus from "./components/ServiceStatus";
import StationDetails from "./components/StationDetails";
import StationPicker from "./components/StationPicker";
import TransitMap from "./components/TransitMap";
import TripDetails from "./components/TripDetails";
import TripTiming from "./components/TripTiming";
import { createMockTrips } from "./data/mockTrips";
import { adaptPlannedTrips } from "./data/tripAdapter";
import { useFavorites } from "./state/favorites";
import { newYorkDate, timeOptions } from "./utils/time";
import { alertsFromStatus, suggestAlternative, tripNotices } from "./utils/trips";

const STATUS_REFRESH_MS = 60_000;
// Demo routes are invented, so they never appear in a production build by accident.
const DEMO_TRIPS = import.meta.env.DEV || import.meta.env.VITE_ENABLE_DEMO_TRIPS === "true";
const TAB_ROOTS = { plan: "search", status: "status", saved: "saved" };

function useServiceStatus() {
  const [state, setState] = useState({ status: "loading", data: null, loadedAt: null });
  const [reloadKey, setReloadKey] = useState(0);
  const reload = useCallback(() => setReloadKey((key) => key + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    setState((previous) => ({ ...previous, status: previous.data ? "refreshing" : "loading" }));
    getServiceStatus({ signal: controller.signal })
      .then((data) => setState({ status: "ready", data, loadedAt: new Date() }))
      .catch((error) => {
        if (error.name !== "AbortError") setState((previous) => ({ ...previous, status: "error" }));
      });
    return () => controller.abort();
  }, [reloadKey]);

  useEffect(() => {
    const timer = setInterval(reload, STATUS_REFRESH_MS);
    return () => clearInterval(timer);
  }, [reload]);

  return { state, reload };
}

const locationOf = (item) =>
  item.kind === "place" ? { place_id: item.place_id } : { station_id: item.id };

export default function App() {
  const { favorites } = useFavorites();
  const [stations, setStations] = useState([]);
  const [stationsLoading, setStationsLoading] = useState(true);
  const [stationsError, setStationsError] = useState(false);
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const [plan, setPlan] = useState({ status: "idle", trips: [], notice: null });
  const [timing, setTiming] = useState({ mode: "now", day: "", time: "" });
  const planRequest = useRef(0);
  const { state: serviceStatus, reload: reloadStatus } = useServiceStatus();

  // Each tab keeps its own page stack so switching tabs never loses your place.
  const [tab, setTab] = useState("plan");
  const [stacks, setStacks] = useState({
    plan: [{ view: "search" }],
    status: [{ view: "status" }],
    saved: [{ view: "saved" }],
  });
  const page = stacks[tab][stacks[tab].length - 1];

  const scrollTop = () => window.scrollTo({ top: 0, behavior: "smooth" });

  const push = useCallback((next) => {
    setStacks((current) => ({ ...current, [tab]: [...current[tab], next] }));
    scrollTop();
  }, [tab]);

  const back = useCallback(() => {
    setStacks((current) => ({
      ...current,
      [tab]: current[tab].length > 1 ? current[tab].slice(0, -1) : current[tab],
    }));
  }, [tab]);

  function switchTab(nextTab) {
    if (nextTab === tab) {
      // Tapping the active tab returns to its first page.
      setStacks((current) => ({ ...current, [tab]: [{ view: TAB_ROOTS[tab] }] }));
    }
    setTab(nextTab);
    scrollTop();
  }

  useEffect(() => {
    let active = true;
    getStations()
      .then((data) => {
        if (active) {
          setStations(data);
          setStationsError(false);
        }
      })
      .catch(() => {
        if (active) setStationsError(true);
      })
      .finally(() => {
        if (active) setStationsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  // Status is polled every minute and already carries every alert.
  const alerts = useMemo(() => alertsFromStatus(serviceStatus.data), [serviceStatus.data]);

  const trips = useMemo(() => {
    const withNotices = plan.trips.map((trip) => ({ ...trip, notices: tripNotices(trip, alerts) }));
    return withNotices.map((trip) => ({ ...trip, alternative: suggestAlternative(trip, withNotices) }));
  }, [plan.trips, alerts]);

  const savedStationIds = favorites.filter((item) => item.kind === "station").map((item) => item.target_id);
  const savedRoutes = favorites.filter((item) => item.kind === "route").map((item) => item.target_id);
  const problemLines = (serviceStatus.data ?? []).filter((item) =>
    ["Delays", "Rerouted", "Part Suspended", "Suspended"].includes(item.status),
  ).length;

  const sameStation = origin && destination && origin.id === destination.id;
  const canPlan = origin && destination && !sameStation && (timing.mode === "now" || timeOptions(timing.day).some((option) => option.value === timing.time));

  async function submitPlan(event) {
    event.preventDefault();
    if (!canPlan) return;
    const requestId = ++planRequest.current;
    // Editing and planning again must not be overwritten by an older, slower answer.
    const update = (next) => {
      if (planRequest.current === requestId) setPlan(next);
    };
    push({ view: "options" });
    update({ status: "loading", trips: [], notice: null });
    try {
      const at = timing.mode === "now" ? null : newYorkDate(timing.day, timing.time).toISOString();
      const when =
        timing.mode === "arrive" ? { arrival_time: at } : timing.mode === "depart" ? { departure_time: at } : {};
      const response = await planTrip(locationOf(origin), locationOf(destination), when);
      const planned = adaptPlannedTrips(response, origin, destination);
      const ready = {
        status: "ready",
        trips: planned,
        notice: planned.length ? null : "No transit routes were found between these places.",
      };
      update(ready);
      const impacts = await Promise.all(
        planned.map((trip) => getTripImpacts(trip.route, trip.departureTime).catch(() => null)),
      );
      update({ ...ready, trips: planned.map((trip, index) => ({ ...trip, impacts: impacts[index] })) });
    } catch (error) {
      const bothStations = origin.kind !== "place" && destination.kind !== "place";
      if (DEMO_TRIPS && error.code === "google_not_configured" && bothStations) {
        update({
          status: "ready",
          trips: createMockTrips(origin, destination),
          notice: "Demo routes: live trip planning turns on when the server has a Google Maps key.",
        });
      } else {
        update({
          status: "error",
          trips: [],
          notice:
            error.code === "google_not_configured"
              ? "Trip planning is not available on this server."
              : error.detail || "Routes could not be planned right now. Please try again.",
        });
      }
    }
  }

  function swapStations() {
    setOrigin(destination);
    setDestination(origin);
  }

  const openStation = (station) => push({ view: "station", station });
  const openLine = (route) => push({ view: "line", route });
  const editTrip = () => setStacks((current) => ({ ...current, plan: [{ view: "search" }] }));

  const replaceTop = (next) =>
    setStacks((current) => ({ ...current, [tab]: [...current[tab].slice(0, -1), next] }));
  const selectedTrip = page.view === "details" ? trips.find((trip) => trip.id === page.tripId) : null;

  const isMapPage = page.view === "search";

  return (
    <div className="app-shell">
      <main className={isMapPage ? "main--map" : ""}>
        {page.view === "search" && (
          <section className="map-screen" aria-label="Route planner">
            <TransitMap stations={stations} onStationSelect={openStation} />
            <div className="planner planner--map">
              <form className="planner-card" onSubmit={submitPlan}>
              {stationsLoading && (
                <div className="state-message">
                  <span className="state-message__spinner" aria-hidden="true" />
                  Loading stations…
                </div>
              )}

              {stationsError && (
                <div className="state-message state-message--error">
                  <strong>Stations could not be loaded.</strong>
                  <span>Make sure the FastAPI backend is running on port 8000.</span>
                  <button type="button" onClick={() => window.location.reload()}>
                    Try again
                  </button>
                </div>
              )}

              {!stationsLoading && !stationsError && (
                <>
                  <div className="planner-card__fields">
                    <StationPicker
                      label="Start"
                      marker="origin"
                      placeholder="Station, address or place"
                      stations={stations}
                      savedIds={savedStationIds}
                      value={origin}
                      onChange={setOrigin}
                    />

                    <button
                      className="swap-button"
                      type="button"
                      onClick={swapStations}
                      aria-label="Swap start and destination"
                      disabled={!origin && !destination}
                    >
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M7 4v14m0 0-3-3m3 3 3-3M17 20V6m0 0-3 3m3-3 3 3" />
                      </svg>
                    </button>

                    <StationPicker
                      label="Destination"
                      marker="destination"
                      placeholder="Station, address or place"
                      stations={stations}
                      savedIds={savedStationIds}
                      value={destination}
                      onChange={setDestination}
                    />
                  </div>

                  {(origin || destination) && (
                    <div className="station-links">
                      {[origin, destination]
                        .filter((item) => item && item.kind !== "place")
                        .filter((station, index, list) => list.findIndex((s) => s.id === station.id) === index)
                        .map((station) => (
                          <button
                            type="button"
                            className="text-button text-button--small"
                            key={station.id}
                            onClick={() => openStation(station)}
                          >
                            {station.name} station info
                          </button>
                        ))}
                    </div>
                  )}

                  <div className="trip-timing">
                    <TripTiming timing={timing} onChange={setTiming} />
                    <button type="button" className="text-button text-button--small" onClick={() => push({ view: "nearby" })}>
                      Near me
                    </button>
                  </div>

                  {sameStation && (
                    <p className="form-error">Start and destination must be different.</p>
                  )}

                  <button className="button button--primary button--full" type="submit" disabled={!canPlan}>
                    View route options
                    <span aria-hidden="true">→</span>
                  </button>
                </>
              )}
              </form>
              <ServiceAlerts alerts={alerts} state={serviceStatus} onReload={reloadStatus} />
            </div>
          </section>
        )}

        {page.view === "options" && origin && destination && (
          <RouteOptions
            origin={origin}
            destination={destination}
            trips={trips}
            status={plan.status}
            notice={plan.notice}
            onSelect={(trip) => push({ view: "details", tripId: trip.id })}
            onModify={editTrip}
          />
        )}

        {page.view === "details" && selectedTrip && (
          <TripDetails
            key={selectedTrip.id}
            trip={selectedTrip}
            onBack={back}
            onEdit={editTrip}
            onSelect={(trip) => replaceTop({ view: "details", tripId: trip.id })}
          />
        )}

        {page.view === "nearby" && (
          <NearbyStations stations={stations} onBack={back} onOpenStation={openStation} />
        )}

        {page.view === "station" && (
          <StationDetails
            key={page.station.id}
            station={page.station}
            onBack={back}
            onOpenLine={openLine}
          />
        )}

        {page.view === "status" && (
          <ServiceStatus
            state={serviceStatus}
            onSelectLine={openLine}
            onReload={reloadStatus}
            savedRoutes={savedRoutes}
          />
        )}

        {page.view === "line" && (
          <LineDetails
            key={page.route}
            route={page.route}
            statusItem={serviceStatus.data?.find((item) => item.route === page.route)}
            stations={stations}
            onBack={back}
            onOpenStation={openStation}
          />
        )}

        {page.view === "saved" && (
          <SavedPanel
            stations={stations}
            statuses={serviceStatus.data}
            onOpenStation={openStation}
            onOpenLine={openLine}
            onGoPlan={() => switchTab("plan")}
          />
        )}
      </main>
      <BottomNav active={tab} onChange={switchTab} alertCount={problemLines} />
    </div>
  );
}
