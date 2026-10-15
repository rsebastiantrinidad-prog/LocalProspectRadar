import { useEffect, useRef, useState } from "react";

import { api, ApiError, type DeepRun, type Stage } from "../api";
import { Alert, Card, Progress, Spinner } from "../components/ui";
import { capitalize, clock, dateTime, num, seconds, usd } from "../format";
import { Report } from "./Report";

export const POLL_MS = 1500;

const STEPS: { stage: Stage; title: string }[] = [
  { stage: "discover", title: "Búsqueda de negocios" },
  { stage: "fetch", title: "Descarga de reseñas" },
  { stage: "classify", title: "Detección de problemas" },
  { stage: "merge", title: "Unificación" },
  { stage: "report", title: "Informe" },
];

type Classify = NonNullable<NonNullable<DeepRun["progress"]>["classify"]>;

// Groq sin cupo: el análisis no está trabajando, está esperando. Cuenta regresiva hasta el próximo intento
// y el ritmo real (el que permite la recarga del cupo diario).
function QuotaPause({ c, now, onSkip, skipping }: { c: Classify; now: number; onSkip: () => void; skipping: boolean }) {
  const pause = c.paused!;
  const at = Date.parse(pause.at), until = Date.parse(pause.until);
  const left = Math.max(0, Math.round((until - now) / 1000));
  const q = c.quota;
  if (pause.reason === "minute") {
    return <Alert kind="info">Groq pidió esperar por el cupo por minuto: sigue a las {clock(pause.until)} (en {seconds(left)}).</Alert>;
  }
  return (
    <Alert kind="warning">
      <div className="stack" style={{ gap: 8 }}>
        <span>
          <strong>Se terminó el cupo diario de Groq{q?.daily_limit ? ` (${num(q.daily_limit)} tokens por día)` : ""}.</strong>{" "}
          El análisis está en pausa: el cupo se recarga de a poco y el próximo intento es a las {clock(pause.until)}
          {left ? ` (en ${seconds(left)})` : " (ahora)"}. En pausa desde las {clock(pause.since)}.
        </span>
        <Progress label="Próximo intento" value={until > at ? Math.min(1, (now - at) / (until - at)) : 1} />
        <span>
          {q?.reviews_per_hour ? `Con este cupo avanza unas ${num(Math.round(q.reviews_per_hour))} reseñas por hora${q.eta_s ? `: faltan ~${seconds(q.eta_s)}` : ""}. ` : ""}
          Lo ya clasificado está guardado: si lo detenés y lo volvés a lanzar otro día, no se paga ni se clasifica de nuevo.
          El plan Developer de Groq sube el cupo.
        </span>
        <div className="row wrap" style={{ gap: 10 }}>
          <button className="btn btn-primary btn-sm" onClick={onSkip} disabled={skipping}>
            {skipping ? "Pasando al informe…" : "Pasar al informe con lo ya clasificado"}
          </button>
          <span className="small">
            o seguí esperando. Si pasás al informe, lo que falta queda pendiente y se completa con «Reanudar».
          </span>
        </div>
      </div>
    </Alert>
  );
}

function RunProgress({ run, stopping, onStop, skipping, onSkip }: {
  run: DeepRun; stopping: boolean; onStop: () => void; skipping: boolean; onSkip: () => void;
}) {
  const p = run.progress ?? {};
  const now = Date.now();
  const c = p.classify;
  // la pausa vale mientras no llegó la hora del próximo intento (con unos segundos de margen para el sondeo)
  const paused = c?.paused && Date.parse(c.paused.until) > now - 10_000 ? c.paused : null;
  const stage = p.stage ?? "discover";
  const current = STEPS.findIndex((s) => s.stage === stage);
  const fetchSkipped = !p.fetch && current > 1;
  const d = p.discover;

  const detail: Record<Stage, string> = {
    discover: d ? `${num(d.found)} de ${num(d.limit)} negocios${d.search.total ? ` · búsqueda ${d.search.current}/${d.search.total}` : ""}` : "Preparando…",
    fetch: p.fetch ? `${p.fetch.runs_done}/${p.fetch.runs_total} corridas · ${num(p.fetch.reviews)} reseñas · ${usd(p.fetch.cost_usd)}`
      : fetchSkipped ? "Ya estaban guardadas" : "Preparando…",
    classify: p.classify ? `${num(p.classify.done)} de ${num(p.classify.total)} reseñas${paused?.reason === "daily" ? " · en pausa: sin cupo de Groq" : ""}` : "",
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
            const state = i < current ? (step.stage === "fetch" && fetchSkipped ? "skipped" : "done")
              : i === current ? `current${step.stage === "classify" && paused ? " paused" : ""}` : "";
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
        {stage === "classify" && c && (
          <div className="stack" style={{ gap: 8 }}>
            {paused && <QuotaPause c={c} now={now} onSkip={onSkip} skipping={skipping} />}
            <Progress label="Detección de problemas" value={c.total ? c.done / c.total : null} />
            <div className="row small muted">
              <span>{num(c.done)} de {num(c.total)} reseñas</span>
              {c.quota?.reviews_per_hour ? (
                // sin cupo diario, la velocidad del modelo no dice nada: manda la recarga del cupo
                <>
                  <span>· al ritmo del cupo diario: ~{num(Math.round(c.quota.reviews_per_hour))} por hora</span>
                  {c.quota.eta_s != null && c.done < c.total ? <span>· faltan ~{seconds(c.quota.eta_s)}</span> : null}
                </>
              ) : (
                <>
                  {c.per_minute ? <span>· {num(Math.round(c.per_minute))} por minuto</span> : null}
                  {c.eta_s != null && c.done < c.total ? <span>· faltan ~{seconds(c.eta_s)}</span> : null}
                </>
              )}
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

// Retoma un análisis detenido, interrumpido o con error: mismos negocios, solo lo que falta.
function ResumeButton({ onResume, resuming }: { onResume: () => void; resuming: boolean }) {
  return (
    <div className="row wrap" style={{ gap: 10 }}>
      <button className="btn btn-primary" onClick={onResume} disabled={resuming}>{resuming ? "Reanudando…" : "Reanudar análisis"}</button>
      <span className="small faint">Sigue desde donde quedó: no vuelve a relevar en Maps ni a pagar o clasificar lo ya hecho.</span>
    </div>
  );
}

export function RunView({ runId, onFinished, onResumed }: { runId: number; onFinished: () => void; onResumed?: () => void }) {
  const [run, setRun] = useState<DeepRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [resuming, setResuming] = useState(false);
  const [skipping, setSkipping] = useState(false);
  const [pollKey, setPollKey] = useState(0); // al reanudar se vuelve a seguir el progreso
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
  }, [runId, pollKey]);

  async function skip() {
    setSkipping(true);
    setError(null);
    try {
      await api.skip(runId);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setSkipping(false);
    }
  }

  async function resume() {
    setResuming(true);
    setError(null);
    try {
      setRun(await api.resume(runId));
      setStopping(false);
      setSkipping(false);
      setPollKey((k) => k + 1);
      onResumed?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setResuming(false);
    }
  }

  const canResume = (run?.params.lead_ids?.length ?? 0) > 0;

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
        <RunProgress run={run} stopping={stopping} onStop={stop} skipping={skipping} onSkip={skip} />
      ) : run.report ? (
        <>
          {run.status === "stopped" && (
            <Alert kind="warning">
              <div className="stack" style={{ gap: 10 }}>
                {run.report.run.skipped_classification || run.report.run.merge_pending ? (
                  <span>
                    <strong>Informe parcial:</strong> se pasó al informe sin esperar el cupo de Groq.{" "}
                    {run.report.run.pending_reviews
                      ? `Quedan ${num(run.report.run.pending_reviews)} reseñas por clasificar${run.report.run.merge_pending ? " y las etiquetas sin unificar" : ""}`
                      : "Quedaron las etiquetas sin unificar"}
                    : reanudalo cuando vuelva el cupo para completarlo.
                  </span>
                ) : (
                  <span><strong>Informe parcial:</strong> el análisis se detuvo antes de terminar.{canResume ? "" : " Para completarlo, volvé a estimar: lo ya pagado y analizado no se repite."}</span>
                )}
                {canResume && <ResumeButton onResume={resume} resuming={resuming} />}
              </div>
            </Alert>
          )}
          <Report run={run} report={run.report} />
        </>
      ) : run.status === "error" ? (
        <Card title="El análisis falló" subtitle={`#${run.id} · ${capitalize(run.params.sector)} · ${dateTime(run.created_at)}`}>
          <div className="stack">
            <Alert kind="error">{run.error ?? "Error desconocido"}</Alert>
            <p className="muted" style={{ margin: 0 }}>
              Lo que se descargó y clasificó antes de la falla quedó guardado ({usd(run.cost_usd)} gastados en Apify): si {canResume ? "lo reanudás" : "volvés a estimar"}, no se paga de nuevo.
            </p>
            {canResume && <ResumeButton onResume={resume} resuming={resuming} />}
          </div>
        </Card>
      ) : (
        <Card title="Análisis interrumpido" subtitle={`#${run.id} · ${capitalize(run.params.sector)} · ${dateTime(run.created_at)}`}>
          <div className="stack">
            <p className="muted" style={{ margin: 0 }}>
              La API se cerró mientras corría. Lo ya descargado y clasificado quedó guardado ({usd(run.cost_usd)} gastados en Apify){canResume ? "." : ": volvé a estimar para completarlo sin pagar de nuevo."}
            </p>
            {canResume && <ResumeButton onResume={resume} resuming={resuming} />}
          </div>
        </Card>
      )}
    </>
  );
}
