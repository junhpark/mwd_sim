// The frame: top band, error bar and the screens (docs/PHASE5.md, design 1).

import { Component, type ErrorInfo, type ReactNode, useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";

import { buildLabel } from "./build";
import { ErrorBar } from "./components/ErrorBar";
import { Placeholder } from "./components/Placeholder";
import { Compare } from "./pages/Compare";
import { Drill } from "./pages/Drill";
import { Replay } from "./pages/Replay";
import { Review } from "./pages/Review";
import { Scenario } from "./pages/Scenario";
import { Rigs } from "./pages/Rigs";
import { Runs } from "./pages/Runs";
import { Sites } from "./pages/Sites";
import { Viewer } from "./pages/Viewer";
import { useMeta } from "./state/meta";
import { usePresent } from "./state/present";
import { useSession } from "./state/session";
import { S } from "./strings";

// The analysis screens: the entry of the top band is lit on these paths.
const ANALYSIS = ["/runs", "/scenario", "/compare"];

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
          <Link to="/">{S.common.toHome}</Link>
        </div>
      </div>
    );
  }
}

/** The analysis screens (Phase 4) behind one entry of the top band. */
function AnalysisMenu() {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const location = useLocation();
  const lastRunId = useSession((state) => state.lastRunId);
  const inside = ANALYSIS.some((path) => location.pathname === path || location.pathname.startsWith(`${path}/`));

  useEffect(() => setOpen(false), [location.pathname]);
  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !root.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const item = ({ isActive }: { isActive: boolean }) => (isActive ? "menu-item active" : "menu-item");
  return (
    <div className="nav-menu" ref={root}>
      <button
        type="button"
        className={inside ? "nav-item nav-button active" : "nav-item nav-button"}
        aria-haspopup="menu"
        aria-expanded={open}
        data-testid="nav-analysis"
        onClick={() => setOpen((now) => !now)}
      >
        {S.nav.analysis} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="menu" role="menu" data-testid="analysis-menu">
          <NavLink to="/runs" end role="menuitem" className={item}>
            {S.nav.runs}
          </NavLink>
          {lastRunId && (
            <NavLink to={`/runs/${encodeURIComponent(lastRunId)}`} role="menuitem" className={item}>
              {S.nav.viewer}
            </NavLink>
          )}
          <NavLink to="/scenario" role="menuitem" className={item}>
            {S.nav.scenario}
          </NavLink>
          <NavLink to="/compare" role="menuitem" className={item}>
            {S.nav.compare}
          </NavLink>
        </div>
      )}
    </div>
  );
}

function TopBar() {
  const drillSessionId = useSession((state) => state.drillSessionId);
  const reviewRunId = useSession((state) => state.reviewRunId);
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
          {S.nav.sites}
        </NavLink>
        {drillSessionId ? (
          <NavLink to={`/drill/${encodeURIComponent(drillSessionId)}`} className={item}>
            {S.nav.drill}
          </NavLink>
        ) : (
          <span className="nav-item disabled" title={S.nav.noDrill} aria-disabled="true">
            {S.nav.drill}
          </span>
        )}
        {reviewRunId ? (
          <NavLink to={`/review/${encodeURIComponent(reviewRunId)}`} className={item}>
            {S.nav.review}
          </NavLink>
        ) : (
          <span className="nav-item disabled" title={S.nav.noReview} aria-disabled="true">
            {S.nav.review}
          </span>
        )}
        <AnalysisMenu />
      </nav>
      <span className="version">{version ? `v${version}` : ""}</span>
    </header>
  );
}

export function App() {
  const load = useMeta((state) => state.load);
  const location = useLocation();
  // Presentation mode of a cockpit screen: the top band and the build line are hidden.
  const presenting = usePresent((state) => state.presenting);
  useEffect(() => {
    void load();
  }, [load]);
  return (
    <div className={presenting ? "app presenting" : "app"}>
      <TopBar />
      <ErrorBar />
      <main className="main">
        <Boundary resetKey={location.pathname}>
          <Routes>
            <Route path="/" element={<Sites />} />
            <Route path="/drill/:sessionId" element={<Drill />} />
            <Route path="/review/:runId" element={<Review />} />
            <Route path="/replay/:runId" element={<Replay />} />
            <Route path="/rigs" element={<Rigs />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/runs/:runId" element={<Viewer />} />
            <Route path="/scenario" element={<Scenario />} />
            {/* The manual screen of Phase 4 is the drill screen now. */}
            <Route path="/manual/*" element={<Navigate to="/" replace />} />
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
