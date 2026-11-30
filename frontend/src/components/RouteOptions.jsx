import { lineColor, lineUsesDarkText } from "../data/lines";
import { timeRangeLabel } from "../utils/time";
import { affectsService } from "../utils/trips";
import { ElevatorSummary } from "./ElevatorRisk";
import TransitIcon from "./TransitIcon";

export default function RouteOptions({ origin, destination, trips, status, notice, onSelect, onModify }) {
  return (
    <section className="trip-results" aria-labelledby="route-options-title">
      <div className="trip-summary">
        <div>
          <h1 id="route-options-title">Choose a route</h1>
          <p>{origin.name} <span aria-hidden="true">→</span> {destination.name}</p>
        </div>
        <button
          type="button"
          className="button button--quiet button--compact"
          onClick={onModify}
        >
          Edit
        </button>
      </div>

      {status === "loading" && (
        <div className="state-message">
          <span className="state-message__spinner" aria-hidden="true" />
          Finding routes…
        </div>
      )}
      {notice && <p className={`demo-notice${status === "error" ? " demo-notice--error" : ""}`}>{notice}</p>}

      <div className="route-options">
        {trips.map((trip) => (
          <button
            type="button"
            className="route-card"
            key={trip.id}
            onClick={() => onSelect(trip)}
          >
            <div className="route-card__top">
              <div className="route-card__duration">
                <strong>{trip.duration} min</strong>
                <span>
                  {timeRangeLabel(trip.departureTime, trip.arrivalTime)}
                </span>
              </div>
              <div className="route-card__meta">
                <span className="route-card__label">{trip.label}</span>
                {trip.live && <span className="status-chip status-chip--good">Live</span>}
                <span className="icon-time">
                  <TransitIcon type="walk" size={15} />
                  {trip.walking} min
                </span>
              </div>
            </div>

            <div className="route-preview" aria-label="Route preview">
              {trip.steps
                .filter((step) => step.type !== "transfer")
                .map((step, index) => {
                  const backgroundColor =
                    step.type === "subway" ? lineColor(step.line) : "#344451";
                  const darkText =
                    step.type === "subway" && lineUsesDarkText(step.line);
                  return (
                  <span
                    className={`route-preview__segment route-preview__segment--${step.type}`}
                    key={`${index}-${step.type}-${step.title}`}
                    style={{
                      backgroundColor,
                      color: darkText ? "#171717" : "#FFFFFF",
                      flexGrow: Math.max(step.duration, 5),
                    }}
                  >
                    <TransitIcon
                      type={step.type === "subway" ? "train" : "walk"}
                      size={14}
                    />
                    {step.type === "subway" && <strong>{step.line}</strong>}
                    <span>{step.duration}m</span>
                  </span>
                );
                })}
            </div>

            {trip.elevators && <ElevatorSummary trip={trip} />}
            {trip.notices.some(affectsService) && (
              <div className="route-alert">
                <span aria-hidden="true">!</span>
                Alert for{" "}
                {Array.from(
                  new Set(trip.notices.filter(affectsService).flatMap((notice) => notice.lines)),
                ).join(", ")}
              </div>
            )}
          </button>
        ))}
      </div>
    </section>
  );
}
