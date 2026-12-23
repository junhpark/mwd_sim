// The frame: top band, error bar and the five screens.

import { Component, type ErrorInfo, type ReactNode, useEffect } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";

import { buildLabel } from "./build";
import { ErrorBar } from "./components/ErrorBar";
import { Placeholder } from "./components/Placeholder";
import { Compare } from "./pages/Compare";
import { Manual } from "./pages/Manual";
import { Scenario } from "./pages/Scenario";
import { Runs } from "./pages/Runs";
import { Viewer } from "./pages/Viewer";
import { useMeta } from "./state/meta";
import { useSession } from "./state/session";
import { S } from "./strings";

class Boundary extends Component<{ children: ReactNode; resetKey: string }, { failed: string | null }> {
  state = { failed: null as string | null };

  static getDerivedStateFromError(error: unknown) {
    return { failed: error instanceof Error ? error.message : String(error) };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error(error, info.componentStack);
  }

  componentDidUpdate(previous: { resetKey: string }) {
    if (previous.resetKey !== this.props.resetKey && this.state.failed) this.setState({ failed: null });
  }

  render() {
    if (this.state.failed === null) return this.props.children;
    return (
      <div className="page">
        <div className="notice notice-error" role="alert">
          <strong>{S.errors.unexpected}</strong>
          <div className="mono">{this.state.failed}</div>
          <Link to="/">{S.common.toRuns}</Link>
        </div>
      </div>
    );
  }
}

function TopBar() {
  const lastRunId = useSession((state) => state.lastRunId);
  const version = useMeta((state) => state.meta?.version);
  const item = ({ isActive }: { isActive: boolean }) => (isActive ? "nav-item active" : "nav-item");
  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <span className="brand-name">{S.app.title}</span>
        <span className="brand-sub">{S.app.subtitle}</span>
      </Link>
      <nav className="nav" aria-label="screens">
        <NavLink to="/" end className={item}>
          {S.nav.runs}
        </NavLink>
        {lastRunId ? (
          <NavLink to={`/runs/${encodeURIComponent(lastRunId)}`} className={item}>
            {S.nav.viewer}
          </NavLink>
        ) : (
          <span className="nav-item disabled" title={S.viewer.noRun}>
            {S.nav.viewer}
          </span>
        )}
        <NavLink to="/scenario" className={item}>
          {S.nav.scenario}
        </NavLink>
        <NavLink to="/manual" className={item}>
          {S.nav.manual}
        </NavLink>
        <NavLink to="/compare" className={item}>
          {S.nav.compare}
        </NavLink>
      </nav>
      <span className="version">{version ? `v${version}` : ""}</span>
    </header>
  );
}

export function App() {
  const load = useMeta((state) => state.load);
  const location = useLocation();
  useEffect(() => {
    void load();
  }, [load]);
  return (
    <div className="app">
      <TopBar />
      <ErrorBar />
      <main className="main">
        <Boundary resetKey={location.pathname}>
          <Routes>
            <Route path="/" element={<Runs />} />
            <Route path="/runs/:runId" element={<Viewer />} />
            <Route path="/scenario" element={<Scenario />} />
            <Route path="/manual" element={<Manual />} />
            <Route path="/manual/:sessionId" element={<Manual />} />
            <Route path="/compare" element={<Compare />} />
            <Route path="/compare/:compareId" element={<Compare />} />
            <Route path="*" element={<Placeholder title={S.common.notFound} text="" />} />
          </Routes>
        </Boundary>
      </main>
      <footer className="buildline" data-testid="build">
        {S.app.build} {buildLabel()}
      </footer>
    </div>
  );
}
