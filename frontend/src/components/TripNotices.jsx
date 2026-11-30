import { cleanAlertText } from "../utils/alerts";

const SCOPES = {
  segment: "Affects your stations",
  line: "Affects the whole line",
  unknown: "May affect this trip",
};

export default function TripNotices({ notices }) {
  return notices.map((notice) => (
    <article key={notice.key}>
      <div>
        <span aria-hidden="true">!</span>
        <strong>
          {notice.lines.join(", ")} · {notice.included ? "Planned work, usually already in these times" : (SCOPES[notice.scope] ?? SCOPES.unknown)}
        </strong>
      </div>
      <p>{cleanAlertText(notice.text)}</p>
    </article>
  ));
}
