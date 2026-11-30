import { elevatorRisk } from "../utils/elevators";
import { dateTimeLabel } from "../utils/time";

const ROLES = { enter: "To enter", transfer: "To change trains", exit: "To leave" };

/** One-line comparison of how much a trip depends on elevators. */
export function ElevatorSummary({ trip }) {
  const risk = elevatorRisk(trip.elevators);
  return (
    <p className={`elevator-summary elevator-summary--${risk.tone}`}>{risk.summary}</p>
  );
}

function ElevatorItem({ item }) {
  return (
    <li className={`equipment-item${item.status === "out_of_service" ? " equipment-item--outage" : ""}`}>
      <div className="equipment-item__top">
        <strong>
          {item.equipment_id} · {item.station_name}
        </strong>
        {item.status === "out_of_service" ? (
          <span className="status-chip status-chip--bad">Out of service</span>
        ) : item.status === "planned_outage" ? (
          <span className="status-chip status-chip--warn">Planned outage soon</span>
        ) : (
          <span className="status-chip status-chip--muted">No reported outage</span>
        )}
      </div>
      {item.serving && <p>{item.serving}</p>}
      <p className="equipment-item__detail">
        {ROLES[item.role]} ·{" "}
        {item.redundant ? "MTA lists a backup" : item.certain ? "No backup listed" : "May be needed, no backup listed"}
        {item.availability != null && <> · {(item.availability * 100).toFixed(1)}% available over the past year</>}
      </p>
      {item.status === "out_of_service" && item.expected_restore_at && (
        <p className="equipment-item__detail">Expected back {dateTimeLabel(item.expected_restore_at)}</p>
      )}
      {!item.redundant && item.alternative_route && (
        <details>
          <summary>If it is out</summary>
          <p className="equipment-item__detail">{item.alternative_route}</p>
        </details>
      )}
    </li>
  );
}

/** Every elevator a step-free trip relies on, weakest links first. */
export default function ElevatorRisk({ trip }) {
  const risk = elevatorRisk(trip.elevators);
  return (
    <section className="detail-card elevator-risk" aria-labelledby="elevator-title">
      <section className="station-section">
        <div className="station-section__heading">
          <h2 id="elevator-title">Elevators on this trip</h2>
          <span className="station-section__count">{trip.elevators.length}</span>
        </div>
        <p className={`elevator-summary elevator-summary--${risk.tone}`}>{risk.summary}</p>
        <ul className="equipment-list">
          {risk.ordered.map((item) => (
            <ElevatorItem item={item} key={item.equipment_id} />
          ))}
        </ul>
        <p className="station-section__note">
          Based on MTA equipment data. Some elevators may be listed that you do not need, and an unreported outage
          would not appear here.
        </p>
      </section>
    </section>
  );
}
