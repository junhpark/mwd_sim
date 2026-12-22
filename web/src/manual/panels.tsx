// The panels of manual control: controls, gauges, depth bar and the list of events.

import { useEffect, useRef, useState } from "react";

import type { Channel, Meta } from "../api/client";
import { formatNumber } from "../format";
import { S } from "../strings";
import {
  type ClientMessage,
  type Hello,
  type HoleInfo,
  type LogLine,
  type Recent,
  rockRuns,
  type SettingInfo,
  sliderRange,
  type Status,
  type Value,
  WINDOW_S,
} from "./live";
import { Spark } from "./Spark";

const M = S.manual;
type Send = (message: ClientMessage) => void;

// ------------------------------------------------------------------- controls

function Setting({
  setting,
  status,
  disabled,
  send,
}: {
  setting: SettingInfo;
  status: Status;
  disabled: boolean;
  send: Send;
}) {
  const set = status.settings[setting.name] ?? null;
  const planned = status.planned[setting.name] ?? null;
  const range = sliderRange(setting, planned);
  // While the slider moves it shows its own value; the server's value takes over afterwards.
  const [draft, setDraft] = useState<number | null>(null);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const change = (text: string) => {
    const value = Number(text);
    if (text.trim() === "" || !Number.isFinite(value) || value <= 0) return;
    setDraft(value);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      send({ type: "set", [setting.name]: value });
      timer.current = window.setTimeout(() => setDraft(null), 800);
    }, 150);
  };

  const shown = draft ?? set ?? planned ?? range.min;
  const limits =
    setting.high == null
      ? M.limitFrom(formatNumber(setting.low ?? 0), setting.unit)
      : M.limits(formatNumber(setting.low ?? 0), formatNumber(setting.high), setting.unit);
  return (
    <div className="setting" data-setting={setting.name}>
      <div className="setting-head">
        <span>{M.settings[setting.name] ?? setting.name}</span>
        <span className="setting-value">
          <input
            type="number"
            className="text-input"
            data-testid={`set-${setting.name}`}
            min={range.min}
            max={range.max}
            step={range.step}
            value={formatNumber(shown)}
            disabled={disabled}
            onChange={(event) => change(event.target.value)}
          />
          <span className="muted">{setting.unit}</span>
        </span>
      </div>
      <input
        type="range"
        data-testid={`slide-${setting.name}`}
        min={range.min}
        max={range.max}
        step={range.step}
        value={Math.min(range.max, Math.max(range.min, shown))}
        disabled={disabled}
        onChange={(event) => change(event.target.value)}
      />
      <div className="setting-foot small muted">
        <span>{limits}</span>
        <span data-testid={`plan-${setting.name}`}>
          {set == null ? M.followsPlan(formatNumber(planned), setting.unit) : M.setByHand}
        </span>
      </div>
    </div>
  );
}

export function Controls({ hello, status, send }: { hello: Hello; status: Status; send: Send }) {
  const [mode, setMode] = useState(status.mode);
  const [target, setTarget] = useState("");
  const [duration, setDuration] = useState("10");
  useEffect(() => setMode(status.mode), [status.mode]);
  const off = !status.hole_open;
  const targetField = hello.mode_targets[mode];
  const targetValue = Number(target);
  const targetOk = !targetField || (target.trim() !== "" && targetValue > 0);
  const seconds = Number(duration) > 0 ? Number(duration) : 10;
  const command = (name: string) =>
    send(
      name === "flush_only" || name === "stop"
        ? { type: "command", command: name, duration_s: seconds }
        : { type: "command", command: name },
    );

  return (
    <div className="manual-controls panel" data-testid="controls">
      <h3>{M.controls}</h3>
      <div className="control-block">
        <label className="control-row">
          <span>{M.mode}</span>
          <select data-testid="mode" value={mode} disabled={off} onChange={(e) => setMode(e.target.value)}>
            {hello.modes.map((name) => (
              <option key={name} value={name}>
                {S.scenario.choices[name] ?? name}
              </option>
            ))}
          </select>
        </label>
        {targetField && (
          <label className="control-row">
            <span>{M.targets[targetField] ?? targetField}</span>
            <input
              type="number"
              className="text-input"
              data-testid="mode-target"
              min={0}
              step="any"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
            />
          </label>
        )}
        <div className="control-row">
          <span className="small muted" data-testid="mode-now">
            {M.modeNow(S.scenario.choices[status.mode] ?? status.mode)}
          </span>
          <button
            className="btn"
            data-testid="mode-apply"
            disabled={off || !targetOk || (mode === status.mode && !targetField)}
            onClick={() =>
              send({
                type: "mode",
                mode,
                ...(targetField ? { [targetField]: targetValue } : {}),
              } as ClientMessage)
            }
          >
            {M.apply}
          </button>
        </div>
      </div>

      <div className="control-block">
        {hello.settings.map((setting) => (
          <Setting key={setting.name} setting={setting} status={status} disabled={off} send={send} />
        ))}
      </div>

      <div className="control-block">
        <label className="control-row">
          <span>{M.duration}</span>
          <span className="setting-value">
            <input
              type="number"
              className="text-input"
              data-testid="duration"
              min={1}
              value={duration}
              onChange={(e) => setDuration(e.target.value)}
            />
            <span className="muted">s</span>
          </span>
        </label>
        <div className="command-buttons">
          {(["flush_only", "stop", "reenter"] as const).map((name) => (
            <button key={name} className="btn" data-testid={`cmd-${name}`} disabled={off} onClick={() => command(name)}>
              {M.commands[name]}
            </button>
          ))}
          <button className="btn btn-danger" data-testid="cmd-abort" disabled={off} onClick={() => command("abort")}>
            {M.commands.abort}
          </button>
        </div>
        <div className="small muted" data-testid="command-count">
          {M.commandCount(status.commands.taken, status.commands.dropped)}
        </div>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------- gauges

/** The channels with a number and a curve: rate, feed, rotation, then what the method adds. */
export function gaugeChannels(channels: string[]): string[] {
  const main = ["rop_m_s", "p_feed_A", "p_rot_in", "rpm"].filter((name) => name === "rop_m_s" || channels.includes(name));
  const more = channels.filter((name) => !main.includes(name) && name !== "p_feed_B" && name !== "p_rot_out");
  return [...main, ...more.slice(0, 2)];
}

function display(value: Value | undefined, channel: Channel | undefined): Value {
  if (value == null) return null;
  return channel ? value * channel.factor + channel.offset : value;
}

function Gauge({
  name,
  channel,
  latest,
  recent,
  colors,
}: {
  name: string;
  channel: Channel | undefined;
  latest: Value | undefined;
  recent: Recent;
  colors: Meta["tracks"]["colors"];
}) {
  return (
    <div className="gauge" data-testid={`gauge-${name}`}>
      <div className="gauge-head">
        <span className="gauge-label" title={name}>
          {channel?.meaning ?? name}
        </span>
        <span className="mono small muted">{name}</span>
      </div>
      <div className="gauge-number">
        <span className="gauge-value" data-testid={`value-${name}`}>
          {formatNumber(display(latest, channel), 3)}
        </span>
        <span className="muted">{channel?.display_unit ?? ""}</span>
      </div>
      <Spark
        t={recent.t}
        values={recent.series[name] ?? []}
        window={WINDOW_S}
        color={colors.measured}
        grid={colors.grid}
      />
    </div>
  );
}

export function Gauges({
  hello,
  latest,
  recent,
  meta,
  channels,
}: {
  hello: Hello;
  latest: Record<string, Value>;
  recent: Recent;
  meta: Meta;
  channels: Map<string, Channel>;
}) {
  return (
    <div className="gauges" data-testid="gauges">
      {gaugeChannels(hello.channels).map((name) => (
        <Gauge
          key={name}
          name={name}
          channel={channels.get(name)}
          latest={latest[name]}
          recent={recent}
          colors={meta.tracks.colors}
        />
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ depth bar

export function DepthBar({ hole, status, meta }: { hole: HoleInfo; status: Status; meta: Meta }) {
  const colors = meta.tracks.colors;
  const length = hole.length_m;
  const share = (md: number) => `${Math.min(100, Math.max(0, (md / length) * 100))}%`;
  const truth = hole.truth;
  const runs = truth ? rockRuns(truth, length) : [];
  const units = truth ? [...new Set(runs.filter((run) => !run.open).map((run) => run.unit))] : [];
  const unitColor = (id: number) => colors.categorical[id % colors.categorical.length]!;
  const trueBottom = status.truth?.bottom_true_m;
  return (
    <div className="depthbar" data-testid="depthbar" data-bottom={status.bottom_m} data-truth={truth ? 1 : 0}>
      <div className="depthbar-title">
        <strong data-testid="depth-now">{formatNumber(status.bottom_m, 3)}</strong>
        <span className="muted"> / {formatNumber(length, 3)} m</span>
      </div>
      <div className="depthbar-body">
        <div className="depthbar-axis small muted">
          <span>0</span>
          <span>{formatNumber(length / 2, 3)}</span>
          <span>{formatNumber(length, 3)}</span>
        </div>
        <div className="depthbar-hole">
          <div className="depthbar-fill" style={{ height: share(status.bottom_m), background: colors.ink_secondary }} />
          <div className="depthbar-bit" style={{ top: share(status.bottom_m), borderColor: colors.bottom }} />
          {trueBottom != null && (
            <div
              className="depthbar-true"
              data-testid="true-bottom"
              style={{ top: share(trueBottom), borderColor: colors.truth }}
              title={M.trueBottom(formatNumber(trueBottom, 4))}
            />
          )}
        </div>
        {truth && (
          <div className="depthbar-rock" data-testid="rock-strip">
            {runs.map((run) => (
              <div
                key={run.from}
                style={{
                  top: share(run.from),
                  height: `${((run.to - run.from) / length) * 100}%`,
                  background: run.open ? colors.void : unitColor(run.unit),
                }}
                title={`${run.open ? M.openSpace : (truth.units[run.unit] ?? run.unit)} ${formatNumber(run.from, 3)}–${formatNumber(run.to, 3)} m`}
              />
            ))}
          </div>
        )}
      </div>
      <div className="depthbar-legend small">
        <span className="legend-item">
          <i style={{ background: colors.ink_secondary, opacity: 0.45 }} />
          {M.drilled}
        </span>
        {truth && (
          <>
            {units.map((id) => (
              <span key={id} className="legend-item">
                <i style={{ background: unitColor(id) }} />
                {truth.units[id] ?? id}
              </span>
            ))}
            {runs.some((run) => run.open) && (
              <span className="legend-item">
                <i style={{ background: colors.void }} />
                {M.openSpace}
              </span>
            )}
            <span className="muted">{M.rockTruth}</span>
          </>
        )}
      </div>
    </div>
  );
}

// ----------------------------------------------------------------- event list

export function LogList({ lines, open }: { lines: LogLine[]; open: Status["open_events"] }) {
  const newest = [...lines].reverse();
  return (
    <div className="manual-events panel" data-testid="events">
      <h3>{M.events}</h3>
      <div className="event-list">
        {open.map((event) => (
          <div key={`open-${event.type}`} className="event-line event-open" data-open={event.type}>
            <span className="event-time">{formatNumber(event.t_start_s, 4)} s</span>
            <span className="event-name">{S.events[event.type] ?? event.type}</span>
            <span className="badge badge-ok">{M.goingOn}</span>
          </div>
        ))}
        {newest.map((line) => (
          <div
            key={line.key}
            className={`event-line${line.kind === "command" ? " event-command" : ""}`}
            data-kind={line.kind}
            data-type={line.type}
            data-taken={line.taken == null ? undefined : line.taken ? 1 : 0}
          >
            <span className="event-time">{formatNumber(line.t_s, 4)} s</span>
            <span className="event-name">
              {line.kind === "command" ? M.commandNames[line.type] ?? line.type : (S.events[line.type] ?? line.type)}
            </span>
            {line.kind === "command" ? (
              <span className={line.taken ? "muted" : "event-dropped"}>
                {line.taken ? M.taken : M.dropped}
                {line.text ? ` · ${line.text}` : ""}
              </span>
            ) : (
              <span className="muted">
                {line.md_m != null ? `${formatNumber(line.md_m, 3)} m` : ""}
                {line.text ? ` · ${line.text}` : ""}
              </span>
            )}
          </div>
        ))}
        {open.length === 0 && lines.length === 0 && <div className="muted">{M.noEvents}</div>}
      </div>
    </div>
  );
}
