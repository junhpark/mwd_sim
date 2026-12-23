// The controls of the console (docs/PHASE5.md, design 5): commands, the control mode
// and the settings. Every input goes to the server, which checks and applies it.

import { useEffect, useRef, useState } from "react";

import { formatNumber } from "../format";
import { type ClientMessage, type Hello, type LogLine, type SettingInfo, sliderRange, type Status } from "../manual/live";
import { S } from "../strings";

const T = S.drill;
type Send = (message: ClientMessage) => void;

/** Why a value of a setting is not taken; null if it is inside the limits. */
export function settingProblem(setting: SettingInfo, value: number): string | null {
  const low = formatNumber(setting.low ?? 0);
  if (!Number.isFinite(value) || value <= 0) return T.needsValue;
  if (setting.low != null && value < setting.low)
    return setting.high == null ? T.belowLimit(low, setting.unit) : T.outsideLimits(low, formatNumber(setting.high), setting.unit);
  if (setting.high != null && value > setting.high) return T.outsideLimits(low, formatNumber(setting.high), setting.unit);
  return null;
}

/** The note of a command that was not taken, in the words of the screen. */
export function dropNote(note: string): string {
  const state = /^not taken in state (\w+)$/.exec(note)?.[1];
  if (state) return T.notInState(T.states[state] ?? state);
  return note === "the hole has ended" ? T.holeEnded : note;
}

function Setting({
  setting,
  status,
  disabled,
  send,
  onProblem,
}: {
  setting: SettingInfo;
  status: Status;
  disabled: boolean;
  send: Send;
  onProblem: (text: string | null) => void;
}) {
  const set = status.settings[setting.name] ?? null;
  const planned = status.planned[setting.name] ?? null;
  const range = sliderRange(setting, planned);
  // While the slider moves it shows its own value; the server's value takes over afterwards.
  const [draft, setDraft] = useState<number | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [bad, setBad] = useState(false);
  const setProblem = (text: string | null) => {
    setBad(text != null);
    onProblem(text);
  };
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const give = (value: number) => {
    setDraft(value);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      send({ type: "set", [setting.name]: value });
      timer.current = window.setTimeout(() => setDraft(null), 800);
    }, 150);
  };
  const typed = (entry: string) => {
    setText(entry);
    if (entry.trim() === "") return;
    const value = Number(entry);
    const why = settingProblem(setting, value);
    setProblem(why);
    if (!why) give(value);
  };
  const shown = draft ?? set ?? planned ?? range.min;
  const limits =
    setting.high == null ? T.limitFrom(formatNumber(setting.low ?? 0)) : T.limits(formatNumber(setting.low ?? 0), formatNumber(setting.high));
  return (
    <div className="cset" data-setting={setting.name} data-by-hand={set != null}>
      <div className="cset-head">
        <span className="cset-name">{T.settings[setting.name] ?? setting.name}</span>
        <input
          type="number"
          className="cset-number"
          data-testid={`set-${setting.name}`}
          aria-label={T.settings[setting.name] ?? setting.name}
          aria-invalid={bad}
          min={range.min}
          max={range.max}
          step={range.step}
          value={text ?? formatNumber(shown)}
          disabled={disabled}
          onChange={(event) => typed(event.target.value)}
          onBlur={() => {
            setText(null);
            setProblem(null);
          }}
        />
        <span className="cset-unit">{setting.unit}</span>
      </div>
      <input
        type="range"
        data-testid={`slide-${setting.name}`}
        aria-label={T.settings[setting.name] ?? setting.name}
        min={range.min}
        max={range.max}
        step={range.step}
        value={Math.min(range.max, Math.max(range.min, shown))}
        disabled={disabled}
        onChange={(event) => {
          setText(null);
          setProblem(null);
          give(Number(event.target.value));
        }}
      />
      <div className="cset-foot">
        <span>{limits}</span>
        <span data-testid={`plan-${setting.name}`} data-by-hand={set != null}>
          {set == null ? (
            T.followsPlan(formatNumber(planned))
          ) : (
            <button
              type="button"
              className="cset-link"
              data-testid={`plan-back-${setting.name}`}
              disabled={disabled || planned == null}
              title={`${T.setByHand}. ${T.toPlanNote}`}
              onClick={() => planned != null && give(planned)}
            >
              {T.toPlan}
            </button>
          )}
        </span>
      </div>
    </div>
  );
}

function Mode({ hello, status, disabled, send }: { hello: Hello; status: Status; disabled: boolean; send: Send }) {
  const [mode, setMode] = useState(status.mode);
  const [target, setTarget] = useState("");
  useEffect(() => setMode(status.mode), [status.mode]);
  const field = hello.mode_targets[mode];
  const value = Number(target);
  const ok = !field || (target.trim() !== "" && value > 0);
  return (
    <div className="cmode">
      <label className="console-label" htmlFor="drill-mode">
        {T.mode}
      </label>
      <select id="drill-mode" className="cselect" data-testid="mode" value={mode} disabled={disabled} onChange={(event) => setMode(event.target.value)}>
        {hello.modes.map((name) => (
          <option key={name} value={name}>
            {S.scenario.choices[name] ?? name}
          </option>
        ))}
      </select>
      {field && (
        <input
          type="number"
          className="cset-number"
          data-testid="mode-target"
          aria-label={T.targets[field] ?? field}
          placeholder={T.targets[field] ?? field}
          title={T.targets[field] ?? field}
          min={0}
          step="any"
          value={target}
          onChange={(event) => setTarget(event.target.value)}
        />
      )}
      <button
        type="button"
        className="cbtn cbtn-small"
        data-testid="mode-apply"
        disabled={disabled || !ok || (mode === status.mode && !field)}
        onClick={() => send({ type: "mode", mode, ...(field ? { [field]: value } : {}) } as ClientMessage)}
      >
        {T.apply}
      </button>
      <span className="cmode-now" data-testid="mode-now" data-mode={status.mode}>
        {T.modeNow(S.scenario.choices[status.mode] ?? status.mode)}
      </span>
    </div>
  );
}

/** What became of the last command: taken, or not taken and why. */
function LastCommand({ lines, status }: { lines: LogLine[]; status: Status }) {
  let last: LogLine | undefined;
  for (let k = lines.length - 1; k >= 0 && !last; k--) if (lines[k]!.kind === "command") last = lines[k];
  return (
    <div className="ccommand" data-testid="command-last" data-type={last?.type ?? ""} data-taken={last ? (last.taken ? 1 : 0) : ""}>
      {last && (
        <span className={last.taken ? "" : "ccommand-dropped"}>
          {T.commandNames[last.type] ?? last.type} · {last.taken ? T.taken : T.dropped}
          {!last.taken && last.text ? ` (${dropNote(last.text)})` : ""}
        </span>
      )}
      <span data-testid="command-count">{T.commandCount(status.commands.taken, status.commands.dropped)}</span>
    </div>
  );
}

export function Commands({ status, send }: { status: Status; send: Send }) {
  const [duration, setDuration] = useState("10");
  const off = !status.hole_open;
  const seconds = Number(duration) > 0 ? Number(duration) : 10;
  const command = (name: string) =>
    send(name === "flush_only" || name === "stop" ? { type: "command", command: name, duration_s: seconds } : { type: "command", command: name });
  return (
    <div className="ccommands">
      {(["stop", "flush_only", "reenter"] as const).map((name) => (
        <button key={name} type="button" className="cbtn" data-testid={`cmd-${name}`} disabled={off} onClick={() => command(name)}>
          {T.commands[name]}
        </button>
      ))}
      <button type="button" className="cbtn cbtn-danger" data-testid="cmd-abort" disabled={off} onClick={() => command("abort")}>
        {T.commands.abort}
      </button>
      <label className="cduration" title={T.durationNote}>
        <input type="number" className="cset-number" data-testid="duration" min={1} value={duration} onChange={(event) => setDuration(event.target.value)} />
        {T.seconds}
      </label>
    </div>
  );
}

export function Settings({ hello, status, lines, send }: { hello: Hello; status: Status; lines: LogLine[]; send: Send }) {
  const off = !status.hole_open;
  // A value that was not sent, and why: said below the settings until another value is given.
  const [problem, setProblem] = useState<{ name: string; text: string } | null>(null);
  return (
    <div className="csettings" data-testid="controls">
      <Mode hello={hello} status={status} disabled={off} send={send} />
      <div className="cset-row">
        {hello.settings.map((setting) => (
          <Setting
            key={setting.name}
            setting={setting}
            status={status}
            disabled={off}
            send={send}
            onProblem={(text) =>
              setProblem((now) => (text ? { name: setting.name, text } : now?.name === setting.name ? null : now))
            }
          />
        ))}
      </div>
      {problem ? (
        <div className="ccommand ccommand-problem" role="alert" data-testid={`problem-${problem.name}`}>
          {T.settings[problem.name] ?? problem.name}: {problem.text}
        </div>
      ) : (
        <LastCommand lines={lines} status={status} />
      )}
    </div>
  );
}
