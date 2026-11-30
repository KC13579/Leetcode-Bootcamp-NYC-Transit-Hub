const KEY = "nyc-transit-hub:commutes";

export function readCommutes() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(KEY) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function writeCommutes(items) {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(items));
  } catch {
    // Private browsing can block storage; the commute still works for this visit.
  }
}

export const STATES = {
  normal: { label: "Normal", tone: "good" },
  slower: { label: "Slower", tone: "warn" },
  changed: { label: "Change route", tone: "warn" },
  no_route: { label: "No subway route", tone: "bad" },
  planned_work: { label: "Planned work", tone: "muted" },
  no_known_work: { label: "Nothing listed", tone: "muted" },
};

const lineList = (trip) => Array.from(new Set(trip.lines)).join(" → ");

/** One sentence telling the rider what to do that day. */
export function advice(day, mode) {
  const later = (minutes) =>
    mode === "arrive" ? `leave ${minutes} min earlier` : `arrive ${minutes} min later`;
  switch (day.state) {
    case "normal":
      return day.extra_minutes >= 2 ? `About as usual; ${later(day.extra_minutes)}.` : "Your usual trip works.";
    case "slower":
      return `Take ${lineList(day.suggested)} and ${later(day.extra_minutes)}.`;
    case "changed": {
      const cost = day.extra_minutes >= 2 ? ` and ${later(day.extra_minutes)}` : " for about the same time";
      const usual =
        day.usual_lines_extra_minutes == null
          ? "Your usual lines do not connect that day."
          : `Staying on your usual lines costs ${day.usual_lines_extra_minutes} min.`;
      return `Take ${lineList(day.suggested)}${cost}. ${usual}`;
    }
    case "no_route":
      return "No subway route works at that time. Check the notices for shuttle buses.";
    case "planned_work":
      return "Planned work is listed. Times are known about a week ahead.";
    default:
      return "No planned work is listed yet. Times are known about a week ahead.";
  }
}

/** Counts for the summary above the calendar. */
export function summarize(days) {
  const affected = days.filter((day) => ["slower", "changed", "no_route"].includes(day.state)).length;
  const computed = days.filter((day) => day.computed).length;
  const listed = days.filter((day) => day.state === "planned_work").length;
  return { affected, computed, listed };
}
