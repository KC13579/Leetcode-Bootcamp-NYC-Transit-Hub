// Decide how alerts affect a planned trip and which option avoids them.

/** Unique alerts carried by the per-line status response. */
export function alertsFromStatus(statuses) {
  const byId = new Map();
  (statuses ?? []).forEach((item) => item.alerts.forEach((alert) => byId.set(alert.id, alert)));
  return Array.from(byId.values());
}

/**
 * Notices for one trip. With an impact analysis each alert is tied to a segment;
 * without one the trip's lines are matched, and the notice says it is unconfirmed.
 */
export function tripNotices(trip, alerts) {
  if (trip.impacts) {
    const byId = new Map(alerts.map((alert) => [alert.id, alert]));
    const notices = new Map();
    trip.impacts.forEach((impact) => {
      const key = impact.alert_ids.join();
      const existing = notices.get(key);
      const line = trip.route.segments[impact.segment_index]?.route_id;
      if (existing) {
        if (line && !existing.lines.includes(line)) existing.lines.push(line);
        if (impact.scope === "segment") existing.scope = "segment";
        return;
      }
      notices.set(key, {
        key,
        lines: line ? [line] : [],
        text: byId.get(impact.alert_ids[0])?.title ?? impact.description,
        scope: impact.scope,
        kind: byId.get(impact.alert_ids[0])?.disruption_type,
        // The engine's schedule already contains planned work, so it needs no second warning.
        included: Boolean(trip.includesPlannedWork && byId.get(impact.alert_ids[0])?.is_planned),
      });
    });
    return Array.from(notices.values());
  }
  return alerts
    .filter((alert) => alert.routes.some((route) => trip.lines.includes(route)))
    .map((alert) => ({
      key: alert.id,
      lines: alert.routes.filter((route) => trip.lines.includes(route)),
      text: alert.title,
      scope: "unknown",
      kind: alert.disruption_type,
    }));
}

/** Station notices (a closed entrance, say) do not change whether the train works. */
export const affectsService = (notice) => notice.kind !== "other" && !notice.included;

/** The quickest option with no service-affecting notice, when this trip has one. */
export function suggestAlternative(trip, trips) {
  if (!trip.notices.some(affectsService)) return null;
  return (
    trips
      .filter((other) => other.id !== trip.id && other.impacts && !other.notices.some(affectsService))
      .sort((a, b) => a.duration - b.duration)[0] ?? null
  );
}
