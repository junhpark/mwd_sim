// The events of the hole and what became of the commands, newest first.

import { formatDuration } from "../format";
import type { LogLine, Status } from "../manual/live";
import { S } from "../strings";
import { dropNote } from "./Controls";

const T = S.drill;

export function EventList({ lines, open }: { lines: LogLine[]; open: Status["open_events"] }) {
  const newest = [...lines].reverse();
  const time = (t_s: number | null) => (t_s == null ? "" : formatDuration(t_s));
  return (
    <section className="event-log" aria-label={T.events} data-testid="events">
      <h2>{T.events}</h2>
      <ol>
        {open.map((event) => (
          <li key={`open-${event.type}`} className="event-row event-row-open" data-open={event.type}>
            <span className="event-row-time">{T.goingOn}</span>
            <span>{S.events[event.type] ?? event.type}</span>
          </li>
        ))}
        {newest.map((line) => (
          <li key={line.key} className="event-row" data-kind={line.kind} data-type={line.type} data-taken={line.taken == null ? undefined : line.taken ? 1 : 0}>
            <span className="event-row-time">{time(line.t_s)}</span>
            {line.kind === "command" ? (
              <span className={line.taken ? "" : "event-row-dropped"}>
                {T.commandNames[line.type] ?? line.type} · {line.taken ? T.taken : T.dropped}
                {!line.taken && line.text ? ` (${dropNote(line.text)})` : ""}
              </span>
            ) : (
              <span>
                {S.events[line.type] ?? line.type}
                {line.md_m != null ? ` · ${line.md_m.toFixed(2)} m` : ""}
              </span>
            )}
          </li>
        ))}
        {open.length === 0 && lines.length === 0 && <li className="event-row event-row-none">{T.noEvents}</li>}
      </ol>
    </section>
  );
}
