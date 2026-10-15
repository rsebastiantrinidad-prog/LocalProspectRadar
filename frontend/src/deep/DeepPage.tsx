import { useCallback, useEffect, useState } from "react";

import { api, type DeepRun } from "../api";
import { Alert, Spinner } from "../components/ui";
import { capitalize, dateTime, plural, usd } from "../format";
import { StatusChip } from "./labels";
import type { Go, Sub } from "../App";
import { SectorDashboard } from "../sector/SectorDashboard";
import { NewAnalysis } from "./NewAnalysis";
import { RunView } from "./RunView";

function History({ runs, activeId, onOpen, wide = false }: {
  runs: DeepRun[] | null; activeId: number | null; onOpen: (id: number) => void; wide?: boolean;
}) {
  return (
    <aside className={`card ${wide ? "history-wide" : "history"}`} aria-label="Análisis anteriores">
      <div className="card-header"><h3>Análisis anteriores</h3></div>
      {runs == null ? (
        <Spinner label="Cargando…" />
      ) : runs.length === 0 ? (
        <p className="muted small">Todavía no hay análisis. El primero aparece acá apenas lo inicies.</p>
      ) : (
        <div className="history-list">
          {runs.map((run) => (
            <button key={run.id} className={`history-item${run.id === activeId ? " active" : ""}`} onClick={() => onOpen(run.id)}>
              <div className="row">
                <span className="history-title">{capitalize(run.params.sector)}</span>
                <span className="spacer" />
                <StatusChip status={run.status} />
              </div>
              <div className="small muted">
                #{run.id} · {dateTime(run.created_at)} · {plural(run.params.lead_ids?.length ?? 0, "negocio", "negocios")}
              </div>
              <div className="small faint">{usd(run.cost_usd)} en Apify</div>
            </button>
          ))}
        </div>
      )}
    </aside>
  );
}

export function DeepPage({ runId, sub, go }: { runId: number | null; sub: Sub | null; go: Go }) {
  const [runs, setRuns] = useState<DeepRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = useCallback(() => {
    api.deepRuns().then((r) => { setRuns(r); setError(null); }).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(loadRuns, [loadRuns]);

  const running = runs?.find((r) => r.status === "running") ?? null;
  const open = (id: number | null) => go("sector", id);
  const tab = runId == null && sub == null ? "panel" : sub === "analisis" || runId != null ? "analisis" : null;

  return (
    <div className="page page-wide">
      <div className="page-header">
        <div>
          <h1>Análisis del sector</h1>
          <p>Elegí un rubro y una zona: se relevan sus negocios en Maps, se leen las reseñas negativas completas de los más quejados y se detectan los dolores que se repiten. El panel cruza todo lo capturado.</p>
        </div>
        <button className="btn btn-primary" onClick={() => go("sector", "nuevo")}>Nuevo análisis</button>
      </div>
      <div className="tabs" role="tablist" aria-label="Vistas del sector">
        <a role="tab" aria-selected={tab === "panel"} className={`tab${tab === "panel" ? " active" : ""}`} href="#/sector">Panel</a>
        <a role="tab" aria-selected={tab === "analisis"} className={`tab${tab === "analisis" ? " active" : ""}`} href="#/sector/analisis">
          Análisis realizados{runs ? ` · ${runs.length}` : ""}
        </a>
        {running && (
          <a className="tab-note" href={`#/sector/${running.id}`}><span className="spinner" aria-hidden /> Análisis en curso: {running.params.sector}</a>
        )}
      </div>
      {error && <div style={{ marginBottom: 16 }}><Alert kind="error">{error}</Alert></div>}
      {runId != null ? (
        <div className="deep-layout">
          <div className="stack">
            <RunView key={runId} runId={runId} onFinished={loadRuns} onResumed={loadRuns} />
          </div>
          <History runs={runs} activeId={runId} onOpen={open} />
        </div>
      ) : sub === "nuevo" ? (
        <NewAnalysis running={running} onOpen={open} onStarted={(run) => { loadRuns(); open(run.id); }} />
      ) : sub === "analisis" ? (
        <History runs={runs} activeId={null} onOpen={open} wide />
      ) : (
        <SectorDashboard onNew={() => go("sector", "nuevo")} />
      )}
    </div>
  );
}
