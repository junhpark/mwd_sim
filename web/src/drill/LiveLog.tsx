// The live log of the drill screen: the depth log of the hole as it grows, on the
// tracks of the viewer (docs/PHASE5.md, design 3). Measured values only.

import { useEffect, useMemo, useRef, useState } from "react";

import type { Meta } from "../api/client";
import { type Hello, type HoleInfo, type Interval, intervalColumns } from "../manual/live";
import { S } from "../strings";
import type { DrawText } from "../tracks/draw";
import { type CurveTrack, depthTracks } from "../tracks/model";
import { TrackView } from "../tracks/TrackView";
import { consoleMeta } from "./theme";

const T = S.drill;
const TEXT: DrawText = {
  eventLabel: (type) => S.events[type] ?? type,
  axisTitle: S.viewer.depthAxis,
  roleLabel: S.viewer.legend,
  blank: S.viewer.blank,
  withheld: S.viewer.withheld,
};

/** The tracks to start with: what the gauges show, without the rotation speed. */
export function defaultTracks(hello: Hello): string[] {
  return hello.gauges.map((gauge) => gauge.channel).filter((channel) => channel !== "rpm");
}

function Picker({ all, chosen, onChange }: { all: { key: string; title: string }[]; chosen: string[]; onChange: (keys: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  return (
    <div className="track-picker" ref={root}>
      <button type="button" className="cbtn cbtn-small" aria-expanded={open} data-testid="track-pick" onClick={() => setOpen((now) => !now)}>
        {T.pickTracks}
      </button>
      {open && (
        <div className="track-menu" data-testid="track-menu">
          {all.map((item) => (
            <label key={item.key} className="track-option">
              <input
                type="checkbox"
                checked={chosen.includes(item.key)}
                onChange={(event) =>
                  // The order of the tracks stays that of the list.
                  onChange(all.map((one) => one.key).filter((key) => (key === item.key ? event.target.checked : chosen.includes(key))))
                }
              />
              {item.title}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

export function LiveLog({ meta, hello, hole, intervals }: { meta: Meta; hello: Hello; hole: HoleInfo; intervals: Interval[] }) {
  const [chosen, setChosen] = useState<string[]>(() => defaultTracks(hello));
  const [cursor, setCursor] = useState<number | null>(null);
  const dark = useMemo(() => consoleMeta(meta), [meta]);
  // The channels that this rig logs, in the order of the viewer's tracks.
  const all = useMemo(() => {
    const names = new Map(meta.channels.map((channel) => [channel.name, channel.meaning || channel.name]));
    const logged = new Set([...hello.channels, "rop_m_s"]);
    const order = defaultTracks(hello);
    return meta.tracks.depth
      .filter((spec) => logged.has(spec.channel))
      .map((spec) => ({ key: spec.channel, title: names.get(spec.channel) ?? spec.channel }))
      .sort((a, b) => (order.indexOf(a.key) + 1 || 99) - (order.indexOf(b.key) + 1 || 99));
  }, [meta, hello]);
  const set = useMemo(() => {
    if (intervals.length === 0) return null;
    const built = depthTracks(
      { interval: { columns: intervalColumns(intervals) } },
      { axis: "depth", truth: false, prediction: false, meta: dark, labels: S.viewer.tracks },
    );
    const curves = new Map(built.tracks.filter((track): track is CurveTrack => track.type === "curve").map((track) => [track.key, track]));
    const tracks = all.flatMap((item) => (chosen.includes(item.key) && curves.has(item.key) ? [curves.get(item.key)!] : []));
    // The whole hole is on the axis from the start: the log grows down into it.
    return { ...built, tracks, extent: [0, hole.length_m] as const };
  }, [intervals, dark, all, chosen, hole.length_m]);

  return (
    <section className="console-log" aria-label={T.log} data-testid="live-log" data-rows={intervals.length} data-tracks={set?.tracks.map((track) => track.key).join(",") ?? ""}>
      <header className="log-head">
        <h2>{T.log}</h2>
        <span className="log-legend" data-testid="log-legend">
          <svg width="18" height="8" aria-hidden="true">
            <line x1="1" y1="4" x2="17" y2="4" stroke={dark.tracks.colors.measured} strokeWidth="2" />
          </svg>
          {S.viewer.legend.measured}
        </span>
        <Picker all={all} chosen={chosen} onChange={setChosen} />
      </header>
      {set && set.tracks.length > 0 ? (
        <TrackView set={set} meta={dark} text={TEXT} cursor={cursor} selection={null} onCursor={setCursor} onPick={() => undefined} resetLabel={S.viewer.resetZoom} />
      ) : (
        <div className="log-empty">{intervals.length === 0 ? T.noLog : T.noTracks}</div>
      )}
    </section>
  );
}
