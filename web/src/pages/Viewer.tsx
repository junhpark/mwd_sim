// The viewer of one run. Tracks and the 3D scene come with the next work items.

import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import { api, type RunSummary } from "../api/client";
import { reportError } from "../state/errors";
import { useSession } from "../state/session";
import { S } from "../strings";

export function Viewer() {
  const { runId = "" } = useParams();
  const [run, setRun] = useState<RunSummary | null>(null);
  const setLastRun = useSession((state) => state.setLastRun);

  useEffect(() => {
    let live = true;
    setRun(null);
    api
      .run(runId)
      .then((summary) => {
        if (!live) return;
        setRun(summary);
        setLastRun(runId);
      })
      .catch(reportError);
    return () => {
      live = false;
    };
  }, [runId, setLastRun]);

  if (!run) return <div className="page muted">{S.common.loading}</div>;
  return (
    <div className="page" data-testid="viewer">
      <h1 data-testid="viewer-run-name">{run.name}</h1>
      <p className="muted">
        {S.runs.engine[run.engine ?? ""] ?? run.engine ?? S.common.none} ·{" "}
        {S.runs.count(run.holes.hole_id?.length ?? 0).replace("실행", "공")}
      </p>
    </div>
  );
}
