const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

/** Summarize how fragile a step-free trip is. */
export function elevatorRisk(elevators) {
  const single = elevators.filter((item) => item.certain && !item.redundant);
  const possible = elevators.filter((item) => !item.certain && !item.redundant);
  const out = elevators.filter((item) => item.status === "out_of_service");
  const rank = (item) =>
    (item.status === "out_of_service" ? 0 : 10) +
    (item.redundant ? 4 : item.certain ? 0 : 2) +
    (item.status === "planned_outage" ? -1 : 0);
  const ordered = [...elevators].sort((a, b) => rank(a) - rank(b));

  let summary;
  if (elevators.length === 0) summary = "No elevators are listed for this trip.";
  else if (single.length === 0 && possible.length === 0) {
    summary = "Every listed elevator has a backup.";
  } else if (single.length === 0) {
    summary = `${plural(possible.length, "elevator")} without a backup may be needed.`;
  } else {
    summary = `${plural(single.length, "elevator")} without a backup: one outage would break this trip.`;
  }
  if (out.length > 0) summary += ` ${plural(out.length, "listed elevator")} out now.`;
  const tone = out.length > 0 || single.length > 2 ? "warn" : single.length + possible.length > 0 ? "muted" : "good";
  return { summary, tone, ordered };
}
