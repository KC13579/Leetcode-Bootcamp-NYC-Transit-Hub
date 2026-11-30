import { dayOptions, newYorkDate, nextSlot, timeOptions, zoneName } from "../utils/time";

/**
 * When to travel. Plain selects replace the browser's date picker, whose text
 * follows the browser language and cannot be set to English.
 */
export default function TripTiming({ timing, onChange }) {
  const days = dayOptions();
  const times = timeOptions(timing.day);

  function changeMode(mode) {
    onChange(mode === "now" || timing.day ? { ...timing, mode } : { mode, ...nextSlot() });
  }

  function changeDay(day) {
    // Moving back to today can leave an already-past time selected.
    const available = timeOptions(day);
    const keep = available.some((option) => option.value === timing.time);
    onChange({ ...timing, day, time: keep ? timing.time : (available[0]?.value ?? "") });
  }

  return (
    <>
      <select aria-label="When to travel" value={timing.mode} onChange={(event) => changeMode(event.target.value)}>
        <option value="now">Leave now</option>
        <option value="depart">Depart at</option>
        <option value="arrive">Arrive by</option>
      </select>
      {timing.mode !== "now" && (
        <>
          <select aria-label="Day" value={timing.day} onChange={(event) => changeDay(event.target.value)}>
            {days.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <select
            aria-label={timing.mode === "arrive" ? "Arrival time" : "Departure time"}
            value={timing.time}
            onChange={(event) => onChange({ ...timing, time: event.target.value })}
          >
            {!times.some((option) => option.value === timing.time) && <option value={timing.time}>Choose a time</option>}
            {times.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {timing.day && timing.time && (
            <span className="trip-timing__zone">
              {zoneName(newYorkDate(timing.day, timing.time))} (New York time)
            </span>
          )}
        </>
      )}
    </>
  );
}
