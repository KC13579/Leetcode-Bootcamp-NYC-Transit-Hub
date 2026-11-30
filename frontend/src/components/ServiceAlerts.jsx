import { useState } from "react";

import { cleanAlertText } from "../utils/alerts";
import { timeLabel } from "../utils/time";
import LineBadge from "./LineBadge";
import "./ServiceAlerts.css";

/** Collapsible list of current alerts. Data comes from the app's shared status poll. */
export default function ServiceAlerts({ alerts, state, onReload }) {
  const [expanded, setExpanded] = useState(false);
  const loading = state.status === "loading";
  const refreshing = loading || state.status === "refreshing";
  const error = state.status === "error";
  const unavailable = error && !state.data;

  return (
    <section className="service-alerts">
      <button
        type="button"
        className="service-alerts-toggle"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        <span>🔔 Service Alerts</span>
        <span className="service-alerts-count">
          {loading ? "Loading..." : unavailable ? "Unavailable" : `${alerts.length} alerts`}
        </span>
        <span aria-hidden="true">{expanded ? "▲" : "▼"}</span>
      </button>

      {expanded && (
        <div className="service-alerts-content">
          <div className="service-alerts-toolbar">
            <span>{state.loadedAt ? `Updated: ${timeLabel(state.loadedAt)}` : "NYC Subway Status"}</span>
            <button type="button" onClick={onReload} disabled={refreshing}>
              ↻ Refresh
            </button>
          </div>

          {error && (
            <p className="service-alerts-error">
              {unavailable
                ? "Unable to load service alerts. Please try again."
                : "Could not refresh alerts. Showing the last update."}
            </p>
          )}
          {state.data && alerts.length === 0 && (
            <p className="service-alerts-empty">No active alerts reported.</p>
          )}

          {alerts.map((alert) => (
            <article className="service-alerts-item" key={alert.id}>
              <div className="service-alerts-routes">
                {alert.routes.map((route) => (
                  <LineBadge line={route} key={route} />
                ))}
              </div>
              <h4>{cleanAlertText(alert.title)}</h4>
              {alert.description && <p>{cleanAlertText(alert.description)}</p>}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
