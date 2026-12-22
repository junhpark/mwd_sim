// The list of runs of the workspace: open, download, remove, bring in a site log.

import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, type RunInfo } from "../api/client";
import { ImportDialog } from "../components/ImportDialog";
import { formatTime } from "../format";
import { reportError } from "../state/errors";
import { S } from "../strings";

function Mark({ on }: { on: boolean }) {
  return <span className={on ? "mark mark-on" : "mark"}>{on ? S.common.yes : S.common.no}</span>;
}

function RemoveButton({ run, onRemoved }: { run: RunInfo; onRemoved: () => void }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  if (run.read_only) {
    return (
      <span className="muted small" title={S.runs.readOnlyHint}>
        {S.runs.readOnly}
      </span>
    );
  }
  if (!asking) {
    return (
      <button className="btn btn-quiet" onClick={() => setAsking(true)}>
        {S.runs.remove}
      </button>
    );
  }
  const remove = async () => {
    setBusy(true);
    try {
      await api.deleteRun(run.run_id);
      onRemoved();
    } catch (error) {
      reportError(error);
      setBusy(false);
      setAsking(false);
    }
  };
  return (
    <span className="confirm">
      <span className="small">{S.runs.confirmRemove}</span>
      <button className="btn btn-danger" disabled={busy} onClick={remove}>
        {S.runs.removeYes}
      </button>
      <button className="btn btn-quiet" disabled={busy} onClick={() => setAsking(false)}>
        {S.common.cancel}
      </button>
    </span>
  );
}

export function Runs() {
  const [runs, setRuns] = useState<RunInfo[] | null>(null);
  const [importing, setImporting] = useState(false);
  const navigate = useNavigate();

  const load = useCallback(() => {
    api
      .runs()
      .then((list) => setRuns(list.runs))
      .catch((error) => {
        setRuns((current) => current ?? []);
        reportError(error);
      });
  }, []);
  useEffect(load, [load]);

  const c = S.runs.columns;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{S.runs.title}</h1>
          <p className="muted">{S.runs.intro}</p>
        </div>
        <div className="page-actions">
          <span className="muted small">{runs ? S.runs.count(runs.length) : ""}</span>
          <button className="btn" data-testid="import-open" onClick={() => setImporting(true)}>
            {S.imports.open}
          </button>
          <Link className="btn btn-primary" to="/scenario">
            {S.runs.newScenario}
          </Link>
        </div>
      </div>
      {importing && <ImportDialog onClose={() => setImporting(false)} onImported={load} />}
      {runs === null ? (
        <p className="muted">{S.common.loading}</p>
      ) : runs.length === 0 ? (
        <div className="notice" data-testid="runs-empty">
          {S.runs.empty}
        </div>
      ) : (
        <table className="table" data-testid="runs-table">
          <thead>
            <tr>
              <th>{c.name}</th>
              <th>{c.kind}</th>
              <th>{c.engine}</th>
              <th className="num">{c.holes}</th>
              <th>{c.truth}</th>
              <th>{c.timeLog}</th>
              <th>{c.created}</th>
              <th>{c.actions}</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr
                key={run.run_id}
                data-testid={`run-${run.run_id}`}
                className="row-link"
                onClick={() => navigate(`/runs/${encodeURIComponent(run.run_id)}`)}
              >
                <td>
                  <Link
                    to={`/runs/${encodeURIComponent(run.run_id)}`}
                    className="run-name"
                    onClick={(event) => event.stopPropagation()}
                  >
                    {run.name}
                  </Link>
                  {run.run_id !== run.name && <div className="muted small mono">{run.run_id}</div>}
                </td>
                <td>
                  <span className={`badge badge-${run.kind}`}>
                    {S.runs.kind[run.kind] ?? run.kind}
                  </span>
                </td>
                <td>{run.engine ? (S.runs.engine[run.engine] ?? run.engine) : S.common.none}</td>
                <td className="num">{run.holes ?? S.common.none}</td>
                <td>
                  <Mark on={run.has_truth} />
                </td>
                <td>
                  <Mark on={run.has_time_log} />
                </td>
                <td className="nowrap">{formatTime(run.created_utc)}</td>
                <td className="actions" onClick={(event) => event.stopPropagation()}>
                  <Link className="btn" to={`/runs/${encodeURIComponent(run.run_id)}`}>
                    {S.runs.open}
                  </Link>
                  <a className="btn btn-quiet" href={api.downloadUrl(run.run_id)} download>
                    {S.runs.download}
                  </a>
                  <RemoveButton run={run} onRemoved={load} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
