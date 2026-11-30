// The app is English-only and about New York, so dates never follow the browser's
// language or time zone. Labels name the zone: EST in winter, EDT in summer.
const LOCALE = "en-US";
const TIME_ZONE = "America/New_York";
const CLOCK = { hour: "numeric", minute: "2-digit" };

const format = (value, options) =>
  new Intl.DateTimeFormat(LOCALE, { timeZone: TIME_ZONE, ...options }).format(new Date(value));

export function timeLabel(value) {
  return value ? format(value, { ...CLOCK, timeZoneName: "short" }) : null;
}

export function dateTimeLabel(value) {
  if (!value) return null;
  return format(value, { weekday: "short", month: "short", day: "numeric", ...CLOCK, timeZoneName: "short" });
}

/** "3:59 PM – 4:34 PM EST": the zone is named once unless it changes on the way. */
export function timeRangeLabel(start, end) {
  const sameZone = zoneName(start) === zoneName(end);
  return `${sameZone ? format(start, CLOCK) : timeLabel(start)} – ${timeLabel(end)}`;
}

/** Zone abbreviation in New York at that moment: EST or EDT. */
export function zoneName(value) {
  return new Intl.DateTimeFormat(LOCALE, { timeZone: TIME_ZONE, timeZoneName: "short" })
    .formatToParts(new Date(value))
    .find((part) => part.type === "timeZoneName").value;
}

const pad = (number) => String(number).padStart(2, "0");

/** The New York calendar day and clock time of a moment. */
function newYork(date) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat(LOCALE, {
      timeZone: TIME_ZONE,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    })
      .formatToParts(date)
      .map((part) => [part.type, part.value]),
  );
  return { day: `${parts.year}-${parts.month}-${parts.day}`, time: `${parts.hour}:${parts.minute}` };
}

/** The moment a New York clock shows this day and time. */
export function newYorkDate(day, time) {
  const wall = Date.parse(`${day}T${time}:00Z`);
  const offsetAt = (instant) => {
    const local = newYork(new Date(instant));
    return Date.parse(`${local.day}T${local.time}:00Z`) - instant;
  };
  // The second pass corrects guesses that fall on the other side of a clock change.
  return new Date(wall - offsetAt(wall - offsetAt(wall)));
}

const SLOT_MINUTES = 15;
const SLOT_MS = SLOT_MINUTES * 60_000;
const DAYS_AHEAD = 14;

/** The next quarter hour, as the default departure or arrival choice. */
export function nextSlot(now = new Date()) {
  return newYork(new Date((Math.floor(now.getTime() / SLOT_MS) + 1) * SLOT_MS));
}

export function dayOptions(now = new Date()) {
  const today = Date.parse(`${newYork(now).day}T00:00:00Z`);
  return Array.from({ length: DAYS_AHEAD }, (_, index) => {
    // Plain calendar days, so they are stepped and labeled in UTC.
    const date = new Date(today + index * 86_400_000);
    const label = new Intl.DateTimeFormat(LOCALE, {
      timeZone: "UTC",
      weekday: "short",
      month: "short",
      day: "numeric",
    }).format(date);
    return {
      value: date.toISOString().slice(0, 10),
      label: index === 0 ? "Today" : index === 1 ? "Tomorrow" : label,
    };
  });
}

/** "Today" or "Sat, Dec 5" for a YYYY-MM-DD New York calendar day. */
export function calendarDayLabel(day, now = new Date()) {
  const label = new Intl.DateTimeFormat(LOCALE, {
    timeZone: "UTC",
    weekday: "short",
    month: "short",
    day: "numeric",
  }).format(new Date(`${day}T00:00:00Z`));
  return day === newYork(now).day ? `Today, ${label}` : label;
}

/** Every quarter hour of a day, without a date. */
export function clockOptions() {
  return Array.from({ length: (24 * 60) / SLOT_MINUTES }, (_, index) => {
    const hour = Math.floor((index * SLOT_MINUTES) / 60);
    const minute = pad((index * SLOT_MINUTES) % 60);
    return {
      value: `${pad(hour)}:${minute}`,
      label: `${hour % 12 || 12}:${minute} ${hour < 12 ? "AM" : "PM"}`,
    };
  });
}

/** Quarter-hour choices, without past times or ones a clock change skips. */
export function timeOptions(day, now = new Date()) {
  if (!day) return [];
  return Array.from({ length: (24 * 60) / SLOT_MINUTES }, (_, index) => {
    const minutes = index * SLOT_MINUTES;
    const time = `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
    return { value: time, date: newYorkDate(day, time) };
  })
    .filter(({ value, date }) => date > now && newYork(date).time === value)
    .map(({ value, date }) => ({ value, label: format(date, CLOCK) }));
}
