// The scenario screen: start from a preset, edit by form or as YAML, see the problems
// at the inputs and the rock before running, run it and open the result.

import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, type Schemas } from "../api/client";
import { forgetCached } from "../api/resource";
import { formatNumber } from "../format";
import { FormProvider } from "../scenario/fields";
import { ScenarioForm, type Section, sectionProblems, SECTIONS } from "../scenario/Form";
import type { Tree } from "../scenario/paths";
import { ScenePanel } from "../scene/ScenePanel";
import { reportError } from "../state/errors";
import { useMeta } from "../state/meta";
import { useScenario } from "../state/scenario";
import { S } from "../strings";

type Preview = Schemas["GeologyPreview"];
type Job = Schemas["Job"];

const DEFAULT_PRESET = "bench_rotary_time";
const POLL_MS = 400;

function usePreview(yaml: string, key: string | null) {
  const [state, setState] = useState<{ key: string | null; preview: Preview | null; failed: boolean }>({
    key: null,
    preview: null,
    failed: false,
  });
  const text = useRef(yaml);
  text.current = yaml;
  useEffect(() => {
    if (key === null) return;
    let live = true;
    api
      .geologyPreview(text.current)
      .then((preview) => live && setState({ key, preview, failed: false }))
      .catch(() => live && setState((old) => ({ ...old, key, failed: true })));
    return () => {
      live = false;
    };
  }, [key]);
  return { preview: state.preview, waiting: key !== null && state.key !== key, failed: state.failed };
}

function Limits({ limits }: { limits: Schemas["ConfigLimits"][] }) {
  const s = S.scenario;
  if (limits.length === 0) return null;
  const side = (value: number | null | undefined) => (value == null ? "–" : formatNumber(value, 4));
  return (
    <section className="panel side-panel" data-testid="limits">
      <h2>{s.limits}</h2>
      <p className="muted small">{s.limitsNote}</p>
      {limits.map((limit) => (
        <table className="mini" key={limit.config_id}>
          <caption>
            {limit.config_id} · {limit.profile ?? limit.method}
          </caption>
          <tbody>
            {limit.settings.map((item) => (
              <tr key={item.field} title={[item.low_source, item.high_source].filter(Boolean).join(" / ")}>
                <td>{s.labels[item.field.replace("control.", "")] ?? item.field}</td>
                <td className="num">
                  {side(item.low)} ~ {side(item.high)} <span className="muted">{item.unit}</span>
                </td>
              </tr>
            ))}
            {limit.torque_max_nm != null && (
              <tr title={limit.torque_max_source ?? ""}>
                <td>{s.torqueMax}</td>
                <td className="num">
                  {side(limit.torque_max_nm)} <span className="muted">N·m</span>
                </td>
              </tr>
            )}
            {limit.rot_power_max_kw != null && (
              <tr title={limit.rot_power_max_source ?? ""}>
                <td>{s.powerMax}</td>
                <td className="num">
                  {side(limit.rot_power_max_kw)} <span className="muted">kW</span>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      ))}
    </section>
  );
}

export function Scenario() {
  const s = S.scenario;
  const navigate = useNavigate();
  const meta = useMeta((state) => state.meta);
  const state = useScenario();
  const { presets, catalog, raw, filled, problems, ok, pending } = state;
  const [tab, setTab] = useState<"form" | "yaml">("form");
  const [section, setSection] = useState<Section>("geology");
  const [saveName, setSaveName] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);

  useEffect(() => {
    void state.loadLists();
  }, []);
  useEffect(() => {
    if (state.preset !== null || state.yaml !== "" || presets.length === 0) return;
    const first = presets.find((preset) => preset.name === DEFAULT_PRESET) ?? presets[0]!;
    void state.open(first.name);
  }, [presets]);

  const scenarioName = typeof raw?.name === "string" ? raw.name : "";
  useEffect(() => setSaveName(scenarioName), [scenarioName]);

  // The rock is built again only when the geology or its seed changes.
  const previewKey = useMemo(() => {
    if (!filled) return null;
    return JSON.stringify([filled.geology, (filled.seeds as Tree | undefined)?.geology]);
  }, [filled]);
  const { preview, waiting, failed } = usePreview(state.yaml, ok ? previewKey : null);
  const rock = useMemo(
    () =>
      preview
        ? {
            info: preview,
            fieldPath: (name: string) => `/scenarios/geology-preview/${preview.preview_id}/${name}.bin`,
          }
        : null,
    [preview],
  );

  // Follow the run until it is done, then open it.
  const running = job !== null && (job.state === "queued" || job.state === "running");
  useEffect(() => {
    if (!job || !running) return;
    const timer = setTimeout(async () => {
      try {
        setJob(await api.job(job.job_id));
      } catch (error) {
        reportError(error);
        setJob(null);
      }
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, running]);
  useEffect(() => {
    if (job?.state !== "done" || !job.run_id) return;
    forgetCached("/runs");
    navigate(`/runs/${encodeURIComponent(job.run_id)}`);
  }, [job, navigate]);

  const run = async () => {
    setNote(null);
    try {
      setJob(await api.startRun(state.yaml));
    } catch (error) {
      reportError(error);
    }
  };
  const save = async () => {
    try {
      const saved = await api.savePreset(saveName.trim(), state.yaml);
      await state.loadLists();
      setNote(s.saved(saved.name));
    } catch (error) {
      setNote(null);
      reportError(error);
    }
  };

  if (!meta || !catalog) return <div className="page muted">{S.common.loading}</div>;
  const formable = raw !== null && (raw.schema_version ?? (raw.rigs ? 1 : 2)) === 2;
  const status = pending ? s.checking : ok ? s.valid(state.holes) : s.invalid(problems.length);

  return (
    <div className="scenario" data-testid="scenario">
      <div className="toolbar">
        <div className="toolbar-group">
          <label htmlFor="preset">{s.preset}</label>
          <select
            id="preset"
            data-testid="preset"
            value={state.preset ?? ""}
            onChange={(event) => {
              setNote(null);
              void state.open(event.target.value);
            }}
          >
            {state.preset === null && <option value="">{s.choosePreset}</option>}
            {presets.map((preset) => (
              <option key={preset.name} value={preset.name} title={preset.note}>
                {preset.name}
                {preset.source === "workspace" ? ` (${s.sourceWorkspace})` : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="toolbar-group">
          <label htmlFor="save-name">{s.saveAs}</label>
          <input
            id="save-name"
            data-testid="save-name"
            className="text-input"
            value={saveName}
            onChange={(event) => setSaveName(event.target.value)}
          />
          <button className="btn" data-testid="save" disabled={saveName.trim() === "" || state.yaml === ""} onClick={save}>
            {s.save}
          </button>
        </div>
        <div className="toolbar-group toolbar-end">
          <span
            className={pending ? "badge" : ok ? "badge badge-ok" : "badge badge-bad"}
            data-testid="status"
            data-ok={!pending && ok ? "1" : "0"}
          >
            {status}
          </span>
          <button
            className="btn btn-primary"
            data-testid="run"
            disabled={!ok || pending || running}
            onClick={run}
          >
            ▶ {s.run}
          </button>
        </div>
      </div>
      {note && (
        <div className="notice notice-ok" data-testid="scenario-note">
          {note}
        </div>
      )}
      {job && job.state !== "done" && (
        <div className={job.state === "failed" ? "notice notice-error" : "notice"} data-testid="job">
          {job.state === "failed" ? (
            `${s.failed}: ${job.error ?? ""}`
          ) : (
            <>
              {job.state === "queued" ? s.queued : s.running(job.done, job.total)}
              <progress value={job.done} max={Math.max(1, job.total)} />
            </>
          )}
        </div>
      )}

      <div className="scenario-body">
        <div className="panel scenario-main">
          <div className="tabs">
            <div className="segmented">
              {(["form", "yaml"] as const).map((name) => (
                <button
                  key={name}
                  className={tab === name ? "btn on" : "btn"}
                  data-testid={`tab-${name}`}
                  onClick={() => setTab(name)}
                >
                  {s.tabs[name]}
                </button>
              ))}
            </div>
            {tab === "form" && formable && (
              <nav className="section-nav">
                {SECTIONS.map((name) => {
                  const count = sectionProblems(name, problems);
                  return (
                    <button
                      key={name}
                      className={section === name ? "section on" : "section"}
                      data-testid={`section-${name}`}
                      onClick={() => setSection(name)}
                    >
                      {s.sections[name]}
                      {count > 0 && <span className="count">{count}</span>}
                    </button>
                  );
                })}
              </nav>
            )}
          </div>
          {tab === "yaml" ? (
            <div className="yaml-tab">
              <p className="muted small">{s.yamlHint}</p>
              <textarea
                data-testid="yaml"
                spellCheck={false}
                value={state.yaml}
                onChange={(event) => state.setYaml(event.target.value)}
              />
            </div>
          ) : formable && raw ? (
            <FormProvider value={{ raw, filled, problems, edit: state.edit }}>
              <ScenarioForm section={section} catalog={catalog} limits={state.limits} />
            </FormProvider>
          ) : (
            <p className="muted form-off" data-testid="form-off">
              {state.yaml === "" ? S.common.loading : raw === null ? s.notYaml : s.oldSchema}
            </p>
          )}
        </div>

        <div className="scenario-side">
          <section className="panel side-panel" data-testid="problems">
            <h2>{s.problems}</h2>
            {problems.length === 0 ? (
              <p className="muted small">{pending ? s.checking : s.noProblems}</p>
            ) : (
              <ul className="problem-list">
                {problems.map((problem, index) => (
                  <li key={index}>
                    <span className="mono">{problem.loc || s.whole}</span> {problem.msg}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section className="panel side-panel preview" data-testid="preview">
            <h2>
              {s.preview}
              {waiting && <span className="muted small"> {s.previewWait}</span>}
            </h2>
            {rock ? (
              <div className="preview-scene">
                <ScenePanel meta={meta} rock={rock} paths={null} />
              </div>
            ) : (
              <p className="muted small">{failed || (!ok && !pending) ? s.previewBad : s.previewWait}</p>
            )}
          </section>
          <Limits limits={state.limits} />
        </div>
      </div>
    </div>
  );
}
