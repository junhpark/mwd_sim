// The first screen: choose a site and start drilling (docs/PHASE5.md, design 2).
// The cards come from the server (/api/sites); this screen only shows them.

import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, type RunInfo, type Schemas } from "../api/client";
import { Help } from "../components/Help";
import { formatNumber, formatTime } from "../format";
import { Pictogram } from "../sites/Pictogram";
import { reportError } from "../state/errors";
import { useSession } from "../state/session";
import { S } from "../strings";

const T = S.sites;
const RECENT = 5;

type Card = Schemas["SiteCard"];
type Values = Schemas["CardValues"];
type Drive = "auto" | "manual";
type Rock = "hidden" | "shown";

/** What can be drilled: a card of the catalog or a scenario kept in the workspace. */
interface Choice {
  key: string;
  title: string;
  summary: string;
  watch: string[];
  values: Values | null;
  problem: string | null;
  open: (truth: boolean) => Promise<Schemas["SessionInfo"]>;
}

function fromCard(card: Card): Choice {
  return {
    key: `site:${card.id}`,
    title: card.title,
    summary: card.summary,
    watch: card.watch,
    values: card.values ?? null,
    problem: card.problem ?? null,
    open: (truth) => api.openSite(card.id, truth),
  };
}

function fromScenario(item: Schemas["WorkspaceSite"]): Choice {
  return {
    key: `saved:${item.name}`,
    title: item.name,
    summary: item.note || T.savedSummary,
    watch: [],
    values: item.values,
    problem: null,
    open: async (truth) => api.openSession((await api.preset(item.name)).yaml, truth),
  };
}

function Facts({ values }: { values: Values }) {
  const [low, high] = values.hole_length_m;
  return (
    <ul className="site-facts">
      <li>{T.methods[values.method] ?? values.method}</li>
      <li>{T.rigs[values.rig_kind] ?? values.rig_kind}</li>
      <li>
        {T.holes(values.holes)} · {T.length(formatNumber(low), formatNumber(high))}
      </li>
    </ul>
  );
}

function Choices<V extends string>({
  label,
  help,
  name,
  value,
  choices,
  notes,
  onChange,
}: {
  label: string;
  help: string;
  name: string;
  value: V;
  choices: Record<string, string>;
  notes: Record<string, string>;
  onChange: (value: V) => void;
}) {
  return (
    <fieldset className="site-choice">
      <legend>
        {label} <Help text={help} />
      </legend>
      <div className="segmented" role="radiogroup" aria-label={label}>
        {Object.entries(choices).map(([key, text]) => (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={value === key}
            className={value === key ? "segment on" : "segment"}
            data-testid={`site-${name}-${key}`}
            onClick={() => onChange(key as V)}
          >
            {text}
          </button>
        ))}
      </div>
      <p className="small muted">{notes[value]}</p>
    </fieldset>
  );
}

export function Sites() {
  const navigate = useNavigate();
  const setDrill = useSession((state) => state.setDrill);
  const [sites, setSites] = useState<Schemas["Sites"] | null>(null);
  const [runs, setRuns] = useState<RunInfo[] | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [drive, setDrive] = useState<Drive>("auto");
  const [rock, setRock] = useState<Rock>("hidden");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .sites()
      .then((data) => live && setSites(data))
      .catch((error) => {
        if (live) setSites({ sites: [], scenarios: [] });
        reportError(error);
      });
    api
      .runs()
      .then((list) => live && setRuns(list.runs))
      .catch(() => live && setRuns([]));
    return () => {
      live = false;
    };
  }, []);

  const cards = (sites?.sites ?? []).map(fromCard);
  const saved = (sites?.scenarios ?? []).map(fromScenario);
  const all = [...cards, ...saved];
  const choice = all.find((item) => item.key === chosen) ?? all.find((item) => !item.problem) ?? null;

  const start = async () => {
    if (!choice) return;
    setBusy(true);
    try {
      const session = await choice.open(rock === "shown");
      setDrill(session.session_id, { drive, from: choice.key, truth: rock === "shown" });
      // The drill screen starts the hole when it is opened from here.
      navigate(`/drill/${encodeURIComponent(session.session_id)}`, { state: { start: true } });
    } catch (error) {
      reportError(error);
      setBusy(false);
    }
  };

  const recent = [...(runs ?? [])]
    .sort((a, b) => (b.created_utc ?? "").localeCompare(a.created_utc ?? ""))
    .slice(0, RECENT);

  return (
    <div className="page sites" data-testid="sites">
      <div className="page-head">
        <div>
          <h1>{T.title}</h1>
          <p className="muted">{T.intro}</p>
        </div>
      </div>
      {sites === null ? (
        <p className="muted">{S.common.loading}</p>
      ) : (
        <div className="sites-body">
          <div className="sites-list">
            <div className="site-cards" data-testid="site-cards">
              {cards.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  className={item.key === choice?.key ? "site-card on" : "site-card"}
                  data-testid={`site-card-${item.key.slice(5)}`}
                  aria-pressed={item.key === choice?.key}
                  disabled={item.problem !== null}
                  onClick={() => setChosen(item.key)}
                >
                  <Pictogram kind={item.values?.site_kind ?? "drift"} />
                  <span className="site-card-text">
                    <span className="site-card-title">{item.title}</span>
                    {item.values && <Facts values={item.values} />}
                    {item.problem && <span className="small site-problem">{T.problem}</span>}
                  </span>
                </button>
              ))}
            </div>
            {saved.length > 0 && (
              <section className="sites-saved" data-testid="sites-saved">
                <h2>{T.saved}</h2>
                <p className="small muted">{T.savedNote}</p>
                <div className="saved-list">
                  {saved.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={item.key === choice?.key ? "saved-item on" : "saved-item"}
                      data-testid={`site-saved-${item.title}`}
                      aria-pressed={item.key === choice?.key}
                      onClick={() => setChosen(item.key)}
                    >
                      <span className="saved-name">{item.title}</span>
                      {item.values && <Facts values={item.values} />}
                    </button>
                  ))}
                </div>
              </section>
            )}
            <section className="sites-recent" data-testid="sites-recent">
              <div className="section-head">
                <h2>{T.recent}</h2>
                <Link to="/runs" className="small">
                  {T.allRuns}
                </Link>
              </div>
              {runs !== null && recent.length === 0 ? (
                <p className="muted">{T.noRecent}</p>
              ) : (
                <ul className="recent-list">
                  {recent.map((run) => (
                    <li key={run.run_id}>
                      <Link to={`/review/${encodeURIComponent(run.run_id)}`} className="recent-name">
                        {run.name}
                      </Link>
                      <span className={`badge badge-${run.kind}`}>{S.runs.kind[run.kind] ?? run.kind}</span>
                      <span className="small muted">
                        {run.holes != null ? T.holes(run.holes) : ""}
                      </span>
                      <span className="small muted nowrap">{formatTime(run.created_utc)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
          <aside className="panel site-detail" data-testid="site-detail">
            {choice ? (
              <>
                <h2 data-testid="site-title">{choice.title}</h2>
                {choice.values && (
                  <p className="small muted site-kind">
                    {T.kinds[choice.values.site_kind] ?? choice.values.site_kind} ·{" "}
                    {T.methods[choice.values.method] ?? choice.values.method}{" "}
                    <Help text={S.help[choice.values.method as "ROTARY" | "TH" | "DTH"] ?? ""} />
                  </p>
                )}
                <p>{choice.summary}</p>
                {choice.watch.length > 0 && (
                  <>
                    <h3>{T.watch}</h3>
                    <ul className="site-watch" data-testid="site-watch">
                      {choice.watch.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </>
                )}
                <Choices
                  label={T.drive}
                  help={S.help.drive}
                  name="drive"
                  value={drive}
                  choices={T.driveChoices}
                  notes={T.driveNotes}
                  onChange={setDrive}
                />
                <Choices
                  label={T.rock}
                  help={S.help.rock}
                  name="rock"
                  value={rock}
                  choices={T.rockChoices}
                  notes={T.rockNotes}
                  onChange={setRock}
                />
                <button
                  type="button"
                  className="btn btn-primary btn-large"
                  data-testid="site-start"
                  disabled={busy || choice.problem !== null}
                  onClick={start}
                >
                  {busy ? T.starting : T.start}
                </button>
                <p className="small muted site-custom">
                  <Link to="/scenario" data-testid="site-custom">
                    {T.custom}
                  </Link>{" "}
                  · {T.customNote}
                </p>
              </>
            ) : (
              <p className="muted">{T.problem}</p>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
