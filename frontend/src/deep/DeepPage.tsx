import { useCallback, useEffect, useState } from "react";

import { api, type DeepRun } from "../api";
import { Alert, Spinner } from "../components/ui";
import { capitalize, dateTime, plural, usd } from "../format";
import { StatusChip } from "./labels";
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

export function DeepPage({ runId, navigate }: { runId: number | null; navigate: (runId: number | null) => void }) {
  const [runs, setRuns] = useState<DeepRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = useCallback(() => {
    api.deepRuns().then((r) => { setRuns(r); setError(null); }).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(loadRuns, [loadRuns]);

  const running = runs?.find((r) => r.status === "running") ?? null;

  return (
    <div className="page page-wide">
      <div className="page-header">
        <div>
          <h1>Análisis del sector</h1>
          <p>Elegí un rubro y una zona: se relevan sus negocios en Maps, se leen las reseñas negativas completas de los más quejados y se detectan los dolores que se repiten, con su evidencia.</p>
        </div>
        {runId != null && <button className="btn btn-secondary" onClick={() => navigate(null)}>Nuevo análisis</button>}
      </div>
      {error && <div style={{ marginBottom: 16 }}><Alert kind="error">{error}</Alert></div>}
      {runId == null ? (
        // nuevo análisis: formulario y mapa a lo ancho; los anteriores, abajo
        <div className="stack">
          <NewAnalysis running={running} onOpen={navigate} onStarted={(run) => { loadRuns(); navigate(run.id); }} />
          <History runs={runs} activeId={null} onOpen={navigate} wide />
        </div>
      ) : (
        <div className="deep-layout">
          <div className="stack">
            <RunView key={runId} runId={runId} onFinished={loadRuns} />
          </div>
          <History runs={runs} activeId={runId} onOpen={navigate} />
        </div>
      )}
    </div>
  );
}
