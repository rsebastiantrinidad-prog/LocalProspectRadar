import { useEffect, useRef, useState } from "react";

import { api, ApiError, type DeepRun, type Stage } from "../api";
import { Alert, Card, Progress, Spinner } from "../components/ui";
import { capitalize, dateTime, num, seconds, usd } from "../format";
import { Report } from "./Report";

export const POLL_MS = 1500;

const STEPS: { stage: Stage; title: string }[] = [
  { stage: "discover", title: "Búsqueda de negocios" },
  { stage: "fetch", title: "Descarga de reseñas" },
  { stage: "classify", title: "Detección de problemas" },
  { stage: "merge", title: "Unificación" },
  { stage: "report", title: "Informe" },
];

function RunProgress({ run, stopping, onStop }: { run: DeepRun; stopping: boolean; onStop: () => void }) {
  const p = run.progress ?? {};
  const stage = p.stage ?? "discover";
  const current = STEPS.findIndex((s) => s.stage === stage);
  const fetchSkipped = !p.fetch && current > 1;
  const d = p.discover;

  const detail: Record<Stage, string> = {
    discover: d ? `${num(d.found)} de ${num(d.limit)} negocios${d.search.total ? ` · búsqueda ${d.search.current}/${d.search.total}` : ""}` : "Preparando…",
    fetch: p.fetch ? `${p.fetch.runs_done}/${p.fetch.runs_total} corridas · ${num(p.fetch.reviews)} reseñas · ${usd(p.fetch.cost_usd)}`
      : fetchSkipped ? "Ya estaban guardadas" : "Preparando…",
    classify: p.classify ? `${num(p.classify.done)} de ${num(p.classify.total)} reseñas` : "",
    merge: stage === "merge" ? "Agrupando etiquetas parecidas…" : "",
    report: "",
    done: "",
  };

  return (
    <Card
      title={`Analizando · ${capitalize(run.params.sector)}`}
      subtitle={`#${run.id} · empezó ${dateTime(run.created_at)}`}
      actions={<button className="btn btn-danger" onClick={onStop} disabled={stopping}>{stopping ? "Deteniendo…" : "Detener"}</button>}
    >
      <div className="stack">
        <div className="steps">
          {STEPS.map((step, i) => {
            const state = i < current ? (step.stage === "fetch" && fetchSkipped ? "skipped" : "done") : i === current ? "current" : "";
            return (
              <div key={step.stage} className={`step ${state}`} aria-current={i === current ? "step" : undefined}>
                <div className="step-title"><span className="step-num">{i < current ? "✓" : i + 1}</span>{step.title}</div>
                <div className="step-detail">{detail[step.stage]}</div>
              </div>
            );
          })}
        </div>

        {stage === "discover" && (
          <div className="stack" style={{ gap: 8 }}>
            <Progress label="Búsqueda de negocios" value={d?.limit ? d.found / d.limit : null} />
            <span className="small muted">El buscador de Maps releva los negocios del rubro en la zona y lee cuántas reseñas negativas tiene cada uno. Es gratis.</span>
          </div>
        )}
        {stage === "fetch" && (
          <div className="stack" style={{ gap: 8 }}>
            <Progress label="Descarga" value={p.fetch?.runs_total ? p.fetch.runs_done / p.fetch.runs_total : null} />
            <span className="small muted">Apify descarga las reseñas negativas de cada negocio. Cada corrida se guarda apenas termina.</span>
          </div>
        )}
        {stage === "classify" && p.classify && (
          <div className="stack" style={{ gap: 8 }}>
            <Progress label="Detección de problemas" value={p.classify.total ? p.classify.done / p.classify.total : null} />
            <div className="row small muted">
              <span>{num(p.classify.done)} de {num(p.classify.total)} reseñas</span>
              {p.classify.per_minute ? <span>· {num(Math.round(p.classify.per_minute))} por minuto</span> : null}
              {p.classify.eta_s != null && p.classify.done < p.classify.total ? <span>· faltan ~{seconds(p.classify.eta_s)}</span> : null}
            </div>
          </div>
        )}
        {(stage === "merge" || stage === "report") && <Progress label="Etapa final" value={null} />}

        {stopping ? (
          <Alert kind="info">Deteniendo: termina el lote en curso y arma un informe parcial con lo ya analizado.</Alert>
        ) : (
          <span className="small faint">Podés cerrar esta página: el análisis sigue en la API. Si lo detenés, lo ya descargado y clasificado queda guardado.</span>
        )}
      </div>
    </Card>
  );
}

export function RunView({ runId, onFinished }: { runId: number; onFinished: () => void }) {
  const [run, setRun] = useState<DeepRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const finished = useRef(onFinished);
  finished.current = onFinished;

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let last: string | null = null;
    const tick = async () => {
      try {
        const r = await api.deepRun(runId);
        if (!alive) return;
        setRun(r);
        setError(null);
        if (last === "running" && r.status !== "running") finished.current();
        last = r.status;
        if (r.status === "running") timer = setTimeout(tick, POLL_MS);
      } catch (e) {
        if (!alive) return;
        setError(e instanceof Error ? e.message : String(e));
        if (!(e instanceof ApiError && e.status === 404)) timer = setTimeout(tick, POLL_MS * 2);
      }
    };
    tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [runId]);

  async function stop() {
    setStopping(true);
    try {
      await api.stop(runId);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setStopping(false);
    }
  }

  if (!run) return error ? <Alert kind="error">{error}</Alert> : <Card><Spinner label="Cargando análisis…" /></Card>;

  return (
    <>
      {error && <Alert kind="error">{error}</Alert>}
      {run.status === "running" ? (
        <RunProgress run={run} stopping={stopping} onStop={stop} />
      ) : run.report ? (
        <>
          {run.status === "stopped" && (
            <Alert kind="warning">
              <strong>Informe parcial:</strong> el análisis se detuvo antes de terminar. Para completarlo, volvé a estimar con las mismas búsquedas: lo ya pagado y analizado no se repite.
            </Alert>
          )}
          <Report run={run} report={run.report} />
        </>
      ) : run.status === "error" ? (
        <Card title="El análisis falló" subtitle={`#${run.id} · ${capitalize(run.params.sector)} · ${dateTime(run.created_at)}`}>
          <div className="stack">
            <Alert kind="error">{run.error ?? "Error desconocido"}</Alert>
            <p className="muted" style={{ margin: 0 }}>
              Lo que se descargó y clasificó antes de la falla quedó guardado ({usd(run.cost_usd)} gastados en Apify): si volvés a estimar, no se paga de nuevo.
            </p>
          </div>
        </Card>
      ) : (
        <Card title="Análisis interrumpido" subtitle={`#${run.id} · ${capitalize(run.params.sector)} · ${dateTime(run.created_at)}`}>
          <p className="muted" style={{ margin: 0 }}>
            La API se cerró mientras corría. Lo ya descargado y clasificado quedó guardado ({usd(run.cost_usd)} gastados en Apify): volvé a estimar para completarlo sin pagar de nuevo.
          </p>
        </Card>
      )}
    </>
  );
}
