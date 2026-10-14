import type { Activity, SearchProgress } from "../api";
import { Card, Progress } from "../components/ui";
import { num } from "../format";

export function LiveProgress({ progress, activity, results, stopping, onStop }: {
  progress: SearchProgress | null;
  activity: Activity[];
  results: number;
  stopping: boolean;
  onStop: () => void;
}) {
  const s = progress?.search;
  const limit = progress?.limit ?? 0;
  const isStopping = stopping || !!progress?.stopping;
  return (
    <Card
      title="Buscando…"
      subtitle={progress?.phase ?? "Abriendo el navegador…"}
      actions={<button className="btn btn-danger" onClick={onStop} disabled={isStopping}>{isStopping ? "Deteniendo…" : "Detener"}</button>}
    >
      <div className="stack" style={{ gap: 12 }}>
        <div className="progress-row">
          <span className="small muted">Búsquedas en Maps</span>
          <Progress label="Búsquedas en Maps" value={s?.total ? s.current / s.total : null} />
          <span className="small num">{s?.total ? `${s.current} de ${s.total}` : "—"}</span>
        </div>
        <div className="progress-row">
          <span className="small muted">Negocios encontrados</span>
          <Progress label="Negocios encontrados" value={limit ? Math.min(1, results / limit) : null} />
          <span className="small num">{num(results)}{limit ? ` de ${num(limit)}` : ""}</span>
        </div>
        {activity.length > 0 && (
          <ul className="activity" aria-label="Actividad reciente">
            {activity.slice(-6).reverse().map((a, i) => (
              <li key={`${a.ts}-${i}`} className={a.kind === "warning" ? "warn" : a.kind === "result" ? "ok" : ""}>
                <span className="faint num">{a.ts}</span> {a.text}
              </li>
            ))}
          </ul>
        )}
        <span className="small faint">
          {isStopping ? "Termina el negocio en curso y conserva todo lo encontrado." : "Los negocios aparecen en el mapa y en la tabla a medida que se encuentran. Si lo detenés, se conserva lo encontrado."}
        </span>
      </div>
    </Card>
  );
}
