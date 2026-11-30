import { useEffect, useState } from "react";

import { getCommuteCalendar } from "../api/client";
import { cleanAlertText } from "../utils/alerts";
import { STATES, advice, readCommutes, summarize, writeCommutes } from "../utils/commute";
import { calendarDayLabel, clockOptions, timeRangeLabel } from "../utils/time";
import LineBadge from "./LineBadge";
import StationPicker from "./StationPicker";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MAX_COMMUTES = 5;

function CommuteForm({ stations, savedIds, onSave, onCancel }) {
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const [mode, setMode] = useState("arrive");
  const [time, setTime] = useState("09:00");
  const [weekdays, setWeekdays] = useState([0, 1, 2, 3, 4]);
  const same = origin && destination && origin.id === destination.id;
  const ready = origin && destination && !same && weekdays.length > 0;

  function submit(event) {
    event.preventDefault();
    if (!ready) return;
    onSave({
      id: `${Date.now()}`,
      origin: { id: origin.id, name: origin.name },
      destination: { id: destination.id, name: destination.name },
      mode,
      time,
      weekdays,
    });
  }

  return (
    <form className="planner-card commute-form" onSubmit={submit}>
      <div className="planner-card__fields">
        <StationPicker
          label="From"
          marker="commute-origin"
          placeholder="Station"
          stations={stations}
          savedIds={savedIds}
          value={origin}
          onChange={setOrigin}
          stationsOnly
        />
        <StationPicker
          label="To"
          marker="commute-destination"
          placeholder="Station"
          stations={stations}
          savedIds={savedIds}
          value={destination}
          onChange={setDestination}
          stationsOnly
        />
      </div>
      <div className="trip-timing">
        <select aria-label="Commute type" value={mode} onChange={(event) => setMode(event.target.value)}>
          <option value="arrive">Arrive by</option>
          <option value="depart">Leave at</option>
        </select>
        <select aria-label="Commute time" value={time} onChange={(event) => setTime(event.target.value)}>
          {clockOptions().map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <span className="trip-timing__zone">New York time</span>
      </div>
      <fieldset className="weekday-picker">
        <legend className="sr-only">Days</legend>
        {WEEKDAYS.map((name, index) => (
          <label key={name} className={weekdays.includes(index) ? "weekday weekday--on" : "weekday"}>
            <input
              type="checkbox"
              checked={weekdays.includes(index)}
              onChange={() =>
                setWeekdays((current) =>
                  current.includes(index)
                    ? current.filter((day) => day !== index)
                    : [...current, index].sort((a, b) => a - b),
                )
              }
            />
            {name}
          </label>
        ))}
      </fieldset>
      {same && <p className="form-error">Start and destination must be different.</p>}
      <button className="button button--primary button--full" type="submit" disabled={!ready}>
        Save commute
      </button>
      {onCancel && (
        <button className="text-button text-button--small" type="button" onClick={onCancel}>
          Cancel
        </button>
      )}
    </form>
  );
}

function CommuteDay({ day, mode }) {
  const state = STATES[day.state];
  const trip = day.suggested ?? (day.computed ? null : day.usual);
  return (
    <li className={`commute-day commute-day--${state.tone}`}>
      <div className="commute-day__top">
        <strong>{calendarDayLabel(day.date)}</strong>
        <span className={`status-chip status-chip--${state.tone}`}>{state.label}</span>
      </div>
      <p>{advice(day, mode)}</p>
      {trip && (
        <p className="commute-day__trip">
          {Array.from(new Set(trip.lines)).map((line) => (
            <LineBadge line={line} key={line} />
          ))}
          <span>
            {timeRangeLabel(trip.departure_time, trip.arrival_time)}
            {!day.computed && " (usual)"}
          </span>
        </p>
      )}
      {day.alerts.length > 0 && (
        <details>
          <summary>
            {day.alerts.length} MTA notice{day.alerts.length === 1 ? "" : "s"}
          </summary>
          <ul className="commute-day__alerts">
            {day.alerts.map((alert) => (
              <li key={alert.id}>{cleanAlertText(alert.title)}</li>
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}

function CommuteCalendar({ commute }) {
  const [state, setState] = useState({ status: "loading", data: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading", data: null });
    getCommuteCalendar(
      {
        origin: { station_id: commute.origin.id },
        destination: { station_id: commute.destination.id },
        [commute.mode === "arrive" ? "arrive_by" : "depart_at"]: commute.time,
        weekdays: commute.weekdays,
      },
      { signal: controller.signal },
    )
      .then((data) => setState({ status: "ready", data }))
      .catch((error) => {
        if (error.name !== "AbortError") setState({ status: "error", data: null, detail: error.detail });
      });
    return () => controller.abort();
  }, [commute, attempt]);

  if (state.status === "loading") {
    return <p className="station-section__message">Checking the next two weeks…</p>;
  }
  if (state.status === "error") {
    return (
      <p className="station-section__message station-section__message--error">
        {state.detail || "The calendar could not be loaded."}{" "}
        <button type="button" className="text-button text-button--small" onClick={() => setAttempt(attempt + 1)}>
          Try again
        </button>
      </p>
    );
  }
  const { days, note } = state.data;
  const { affected, computed, listed } = summarize(days);
  return (
    <>
      {note ? (
        <p className="station-section__message">{note}</p>
      ) : (
        <p className="station-section__summary">
          {computed === 0
            ? "Planned work times are not available right now."
            : affected === 0
              ? `No change to your commute on the ${computed} day${computed === 1 ? "" : "s"} with known times.`
              : `${affected} of ${computed} day${computed === 1 ? "" : "s"} with known times affect your commute.`}
          {listed > 0 && ` Planned work is listed on ${listed} later day${listed === 1 ? "" : "s"}.`}
        </p>
      )}
      <ol className="commute-days">
        {days.map((day) => (
          <CommuteDay day={day} mode={commute.mode} key={day.date} />
        ))}
      </ol>
      <p className="station-section__note">
        Compares your usual trip with MTA schedules that include most planned work for the next seven days. Same-day
        delays are not predicted.
      </p>
    </>
  );
}

/** Saved commutes and what the next two weeks of planned work mean for them. */
export default function CommutePage({ stations, savedIds }) {
  const [commutes, setCommutes] = useState(readCommutes);
  const [selectedId, setSelectedId] = useState(() => readCommutes()[0]?.id ?? null);
  const [adding, setAdding] = useState(false);
  const selected = commutes.find((item) => item.id === selectedId) ?? commutes[0] ?? null;

  function update(items) {
    setCommutes(items);
    writeCommutes(items);
  }

  function save(commute) {
    update([...commutes, commute]);
    setSelectedId(commute.id);
    setAdding(false);
  }

  const timeText = (commute) => {
    const label = clockOptions().find((option) => option.value === commute.time)?.label ?? commute.time;
    return `${commute.mode === "arrive" ? "Arrive by" : "Leave at"} ${label}`;
  };

  return (
    <section className="commute-page" aria-labelledby="commute-title">
      <div className="detail-hero">
        <span className="route-card__label">Plan B</span>
        <h1 id="commute-title">Your commute</h1>
        <p>See which days planned work will change your trip, and what to take instead.</p>
      </div>

      {commutes.length > 0 && (
        <div className="commute-tabs">
          {commutes.map((commute) => (
            <button
              type="button"
              key={commute.id}
              className={commute === selected ? "commute-tab commute-tab--on" : "commute-tab"}
              aria-pressed={commute === selected}
              onClick={() => setSelectedId(commute.id)}
            >
              <strong>
                {commute.origin.name} → {commute.destination.name}
              </strong>
              <small>{timeText(commute)}</small>
            </button>
          ))}
        </div>
      )}

      {(adding || commutes.length === 0) && (
        <CommuteForm
          stations={stations}
          savedIds={savedIds}
          onSave={save}
          onCancel={commutes.length > 0 ? () => setAdding(false) : null}
        />
      )}

      {commutes.length > 0 && !adding && (
        <div className="commute-actions">
          {commutes.length < MAX_COMMUTES && (
            <button type="button" className="text-button text-button--small" onClick={() => setAdding(true)}>
              Add a commute
            </button>
          )}
          <button
            type="button"
            className="text-button text-button--small"
            onClick={() => update(commutes.filter((item) => item !== selected))}
          >
            Remove this commute
          </button>
        </div>
      )}

      {selected && !adding && <CommuteCalendar commute={selected} key={selected.id} />}
    </section>
  );
}
