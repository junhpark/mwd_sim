// Pieces of the cockpit screens for showing them to an audience (docs/PHASE5.md,
// design 8): the caption of an event, the buttons of presentation mode and the help
// of the keys.

import { useEffect, useRef, useState } from "react";

import type { LogLine } from "../manual/live";
import { usePresent } from "../state/present";
import { S } from "../strings";
import { newestAfter } from "./shortcuts";
import { present } from "./useShortcuts";

const T = S.demo;
export const CAPTION_S = 4;

interface Told {
  kind: string;
  type: string;
  md_m: number | null;
}

const idOf = (type: string, md_m: number | null) => `${type}@${md_m == null ? "" : md_m.toFixed(3)}`;

/** The newest event, by its name and depth, for a few seconds under the 3D picture:
 * an event is told when it begins (it is in `open` then) or, if it was never seen
 * open, when its line comes. Events of the rock come only while rock view is on. */
export function EventCaption({
  lines,
  open,
  rockOn,
  scope,
}: {
  lines: LogLine[];
  open: readonly { type: string; md_start_m: number | null }[];
  rockOn: boolean;
  scope: string;
}) {
  const [shown, setShown] = useState<Told | null>(null);
  // What was there when the screen (or the hole) opened is not news.
  const seen = useRef<{ scope: string; key: number; told: Set<string> } | null>(null);
  useEffect(() => {
    const last = lines.reduce((most, line) => Math.max(most, line.key), -1);
    const going = open.map((event) => idOf(event.type, event.md_start_m));
    if (seen.current?.scope !== scope) {
      seen.current = { scope, key: last, told: new Set(going) };
      setShown(null);
      return;
    }
    const memo = seen.current;
    const begun = open.find((event) => !memo.told.has(idOf(event.type, event.md_start_m)));
    going.forEach((id) => memo.told.add(id));
    const fresh = lines.filter((line) => !(line.kind === "event" && memo.told.has(idOf(line.type, line.md_m))));
    const line = newestAfter(fresh, memo.key, rockOn ? ["event", "truth"] : ["event"]);
    memo.key = Math.max(memo.key, last);
    if (begun) setShown({ kind: "event", type: begun.type, md_m: begun.md_start_m });
    else if (line) setShown({ kind: line.kind, type: line.type, md_m: line.md_m });
  }, [lines, open, rockOn, scope]);
  useEffect(() => {
    if (!shown) return;
    const timer = window.setTimeout(() => setShown(null), CAPTION_S * 1000);
    return () => window.clearTimeout(timer);
  }, [shown]);
  if (!shown || (shown.kind === "truth" && !rockOn)) return null;
  return (
    <div className="event-caption" role="status" data-testid="caption" data-type={shown.type} data-kind={shown.kind}>
      {shown.kind === "truth" && <small>{T.truthSide}</small>}
      <strong>{S.events[shown.type] ?? shown.type}</strong>
      {shown.md_m != null && <span>{shown.md_m.toFixed(2)} m</span>}
    </div>
  );
}

/** The buttons of the top line: presentation mode and the help of the keys. */
export function DemoButtons() {
  const { presenting, help, setHelp } = usePresent();
  return (
    <>
      <button
        type="button"
        className={presenting ? "cbtn cbtn-on" : "cbtn"}
        aria-pressed={presenting}
        title={T.presentNote}
        data-testid="present"
        onClick={() => present(!presenting)}
      >
        {presenting ? T.leave : T.present}
      </button>
      <button type="button" className="cbtn cbtn-round" aria-pressed={help} aria-label={T.help} title={T.help} data-testid="help" onClick={() => setHelp(!help)}>
        ?
      </button>
    </>
  );
}

/** The keys, as a table over the screen. */
export function ShortcutHelp({ speeds }: { speeds: string[] }) {
  const { help, setHelp } = usePresent();
  if (!help) return null;
  const rows: [string, string][] = [
    ["Space", T.keys.toggle],
    [`1 ~ ${speeds.length}`, T.keys.speed(speeds.join(", "))],
    ["R", T.keys.rock],
    ["C", T.keys.camera],
    ["N", T.keys.next],
    ["F", T.keys.present],
    ["Esc", T.keys.leave],
    ["?", T.keys.help],
  ];
  return (
    <div className="key-help" role="dialog" aria-label={T.help} data-testid="key-help">
      <header>
        <h2>{T.help}</h2>
        <button type="button" className="cbtn cbtn-small" onClick={() => setHelp(false)}>
          {S.common.close}
        </button>
      </header>
      <table>
        <tbody>
          {rows.map(([key, text]) => (
            <tr key={key}>
              <th scope="row">
                <kbd>{key}</kbd>
              </th>
              <td>{text}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>{T.keysNote}</p>
    </div>
  );
}
