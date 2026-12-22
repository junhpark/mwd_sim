// The import window (docs/PHASE4.md, work item 12): a log as CSV and its mapping are
// sent to the server, and what the checker of the data contract says is shown. The
// run is made by the server; nothing is read or converted here.

import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError, type Schemas } from "../api/client";
import { S } from "../strings";

type Result = Schemas["ImportResult"];
const T = S.imports;

function Findings({ result }: { result: Result }) {
  if (result.findings.length === 0) return <p className="muted small">{T.noFindings}</p>;
  const c = T.columns;
  return (
    <table className="table table-compact" data-testid="import-findings">
      <thead>
        <tr>
          <th>{c.severity}</th>
          <th>{c.check}</th>
          <th>{c.table}</th>
          <th>{c.hole}</th>
          <th className="num">{c.count}</th>
          <th>{c.message}</th>
        </tr>
      </thead>
      <tbody>
        {result.findings.map((finding, i) => (
          <tr key={i} data-severity={finding.severity}>
            <td>
              <span className={`badge ${finding.severity === "error" ? "badge-bad" : "badge-warn"}`}>
                {T.severity[finding.severity] ?? finding.severity}
              </span>
            </td>
            <td className="mono">{finding.check}</td>
            <td className="mono">{finding.table}</td>
            <td>{finding.hole_id ?? ""}</td>
            <td className="num">{finding.count}</td>
            <td>{finding.message}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ImportDialog({ onClose, onImported }: { onClose: () => void; onImported: () => void }) {
  const navigate = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [mapping, setMapping] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);

  const send = async (keep: boolean) => {
    if (!file || !mapping) return;
    setBusy(true);
    setFailure(null);
    try {
      const answer = await api.importLog(file, mapping, name.trim() || undefined, keep);
      setResult(answer);
      if (answer.run_id) onImported();
    } catch (error) {
      setResult(null);
      setFailure(error instanceof ApiError ? error : new ApiError(0, "error", String(error)));
    } finally {
      setBusy(false);
    }
  };
  const errors = result ? result.findings.filter((f) => f.severity === "error").length : 0;
  const change = () => {
    setResult(null);
    setFailure(null);
  };

  return (
    <div className="modal-back" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label={T.title}
        data-testid="import-dialog"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="modal-head">
          <h2>{T.title}</h2>
          <button className="btn btn-icon" aria-label={T.close} onClick={onClose}>
            ×
          </button>
        </div>
        <p className="muted small">{T.intro}</p>
        <div className="fields">
          <label className="field">
            <span>{T.file}</span>
            <input
              type="file"
              accept=".csv,.txt,text/csv"
              data-testid="import-file"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                change();
              }}
            />
          </label>
          <label className="field">
            <span>{T.mapping}</span>
            <input
              type="file"
              accept=".yaml,.yml"
              data-testid="import-mapping"
              onChange={(e) => {
                setMapping(e.target.files?.[0] ?? null);
                change();
              }}
            />
          </label>
          <label className="field">
            <span>{T.name}</span>
            <input
              data-testid="import-name"
              value={name}
              placeholder={T.namePlaceholder}
              maxLength={64}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
        </div>

        {failure && (
          <div className="notice notice-error" data-testid="import-failure" data-code={failure.code}>
            <strong>{T.failed[failure.code] ?? failure.code}</strong>
            <div className="small">{failure.message}</div>
            {failure.errors.length > 0 && (
              <ul className="plain-list small mono">
                {failure.errors.map((item, i) => (
                  <li key={i}>
                    {item.loc ? `${item.loc}: ` : ""}
                    {item.msg}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {result && (
          <div className="import-result" data-testid="import-result" data-ok={result.ok ? 1 : 0}>
            <div className={`notice ${result.ok ? "notice-ok" : "notice-error"}`}>
              {result.ok ? T.done : result.run_id ? T.keptWithErrors(errors) : T.refused(errors)}{" "}
              <span className="muted">
                {Object.entries(result.rows)
                  .filter(([table]) => table === "interval" || table === "sample")
                  .map(([table, n]) => T.rows(T.table[table] ?? table, n))
                  .join(", ")}
              </span>
            </div>
            <h3>{T.findings}</h3>
            <Findings result={result} />
          </div>
        )}

        <div className="modal-actions">
          {result?.run_id ? (
            <button
              className="btn btn-primary"
              data-testid="import-view"
              onClick={() => navigate(`/runs/${encodeURIComponent(result.run_id!)}`)}
            >
              {T.openRun}
            </button>
          ) : (
            <>
              {result && !result.ok && (
                <button className="btn" data-testid="import-keep" disabled={busy} onClick={() => send(true)}>
                  {T.keepAnyway}
                </button>
              )}
              <button
                className="btn btn-primary"
                data-testid="import-run"
                disabled={!file || !mapping || busy}
                onClick={() => send(false)}
              >
                {busy ? T.busy : T.run}
              </button>
            </>
          )}
          <button className="btn btn-quiet" onClick={onClose}>
            {T.close}
          </button>
        </div>
      </div>
    </div>
  );
}
