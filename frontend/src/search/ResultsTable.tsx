import { useMemo, useState } from "react";

import { api, type Lead, type WebsiteType } from "../api";
import { Alert, Card } from "../components/ui";
import { num, pct, plural } from "../format";
import { WEB, WEB_ORDER } from "./web";

type Sort = "score" | "complaints" | "reviews" | "distance" | "name";

const SORTS: Record<Sort, { label: string; compare: (a: Lead, b: Lead) => number }> = {
  score: { label: "Puntaje de prospecto", compare: (a, b) => b.lead_score - a.lead_score || b.reviews_count - a.reviews_count },
  complaints: { label: "% de quejas", compare: (a, b) => (b.reputation?.negative_ratio ?? -1) - (a.reputation?.negative_ratio ?? -1) },
  reviews: { label: "Cantidad de reseñas", compare: (a, b) => b.reviews_count - a.reviews_count },
  distance: { label: "Distancia al centro", compare: (a, b) => (a.distance_km ?? 1e9) - (b.distance_km ?? 1e9) },
  name: { label: "Nombre", compare: (a, b) => a.name.localeCompare(b.name, "es") },
};

function shortUrl(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
}

export function ResultsTable({ runId, leads, live, selectedId, onSelect, onSaved, onOpenProspects }: {
  runId: number;
  leads: Lead[];
  live: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onSaved: (ids: string[]) => void;
  onOpenProspects?: () => void;
}) {
  const [web, setWeb] = useState<WebsiteType | "all">("all");
  const [text, setText] = useState("");
  const [onlyComplaints, setOnlyComplaints] = useState(false);
  const [sort, setSort] = useState<Sort>("score");
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const l of leads) c[l.website_type] = (c[l.website_type] ?? 0) + 1;
    return c;
  }, [leads]);
  const hasReputation = leads.some((l) => l.reputation?.total);

  const shown = useMemo(() => {
    const q = text.trim().toLowerCase();
    return leads
      .filter((l) => web === "all" || l.website_type === web)
      .filter((l) => !q || `${l.name} ${l.query_category} ${l.address ?? ""}`.toLowerCase().includes(q))
      .filter((l) => !onlyComplaints || (l.reputation?.negative_ratio ?? 0) >= 0.15)
      .sort(SORTS[sort].compare);
  }, [leads, web, text, onlyComplaints, sort]);

  const selected = [...checked].filter((id) => leads.some((l) => l.id === id));
  const allShownChecked = shown.length > 0 && shown.every((l) => checked.has(l.id));
  const toggle = (id: string) => setChecked((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const toggleShown = () => setChecked((prev) => {
    const next = new Set(prev);
    for (const l of shown) {
      if (allShownChecked) next.delete(l.id);
      else next.add(l.id);
    }
    return next;
  });

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const { saved } = await api.saveResults(runId, selected);
      onSaved(selected);
      setChecked(new Set());
      setMessage({ kind: "info", text: `${plural(saved, "negocio guardado", "negocios guardados")} en Mis prospectos.` });
    } catch (e) {
      setMessage({ kind: "error", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card
      title={`Negocios encontrados · ${num(leads.length)}`}
      subtitle={live ? "Se actualiza en vivo mientras la búsqueda sigue." : "Hacé clic en un negocio para verlo en el mapa."}
      actions={
        <>
          <a className="btn btn-ghost btn-sm" href={api.exportUrl(runId, "xlsx", selected)} download>
            {selected.length ? `Exportar ${selected.length} a Excel` : "Exportar todo a Excel"}
          </a>
          <a className="btn btn-ghost btn-sm" href={api.exportUrl(runId, "csv", selected)} download>CSV</a>
          <button className="btn btn-primary btn-sm" disabled={!selected.length || saving} onClick={save}>
            {saving ? "Guardando…" : `Guardar en Mis prospectos${selected.length ? ` (${selected.length})` : ""}`}
          </button>
        </>
      }
    >
      <div className="filters">
        <button className={`chip${web === "all" ? " selected" : ""}`} onClick={() => setWeb("all")}>Todos · {leads.length}</button>
        {WEB_ORDER.map((t) => (
          <button key={t} className={`chip ${WEB[t].chip}${web === t ? " selected" : ""}`} title={WEB[t].help}
            onClick={() => setWeb(web === t ? "all" : t)}>
            {WEB[t].label} · {counts[t] ?? 0}
          </button>
        ))}
        {hasReputation && (
          <label className="check small" style={{ alignItems: "center" }}>
            <input type="checkbox" checked={onlyComplaints} onChange={(e) => setOnlyComplaints(e.target.checked)} />
            <span>Con 15% de quejas o más</span>
          </label>
        )}
        <span className="spacer" />
        <input className="input" style={{ width: 200 }} placeholder="Buscar por nombre…" value={text}
          onChange={(e) => setText(e.target.value)} aria-label="Buscar por nombre" />
        <span className="row nowrap">
          <label className="small muted" htmlFor="sort-leads">Ordenar por</label>
          <select id="sort-leads" className="select" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            {(Object.keys(SORTS) as Sort[]).map((k) => <option key={k} value={k}>{SORTS[k].label}</option>)}
          </select>
        </span>
      </div>

      {message && (
        <div style={{ marginBottom: 12 }}>
          <Alert kind={message.kind}>
            {message.text}
            {message.kind === "info" && onOpenProspects && (
              <> <a href="#/prospectos" onClick={(e) => { e.preventDefault(); onOpenProspects(); }}>Ir a Mis prospectos →</a></>
            )}
          </Alert>
        </div>
      )}
      {!hasReputation && leads.length > 0 && !live && (
        <div style={{ marginBottom: 12 }}>
          <Alert kind="info">Esta búsqueda no tiene reputación (estrellas y % de quejas). Repetila para obtenerla.</Alert>
        </div>
      )}

      {leads.length === 0 ? (
        <p className="empty">{live ? "Todavía no hay negocios: van a aparecer acá." : "Esta búsqueda no encontró negocios dentro de la zona."}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th><input type="checkbox" checked={allShownChecked} onChange={toggleShown} aria-label="Marcar todos los visibles" /></th>
                <th>Negocio</th>
                <th>Web</th>
                <th>Teléfono</th>
                <th className="right">Rating</th>
                <th className="right" title="Reseñas de 1 y 2★ sobre el total">% quejas</th>
                <th className="right" title="Reseñas de 4 y 5★ sobre el total">Recomiendan</th>
                <th className="right" title="Puntaje de prospecto (0 a 100): más alto = mejor oportunidad">Puntaje</th>
                <th className="right">Distancia</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {shown.map((l) => {
                const rep = l.reputation;
                return (
                  <tr key={l.id} className={`clickable${l.id === selectedId ? " selected" : ""}`} onClick={() => onSelect(l.id)}>
                    <td onClick={(e) => e.stopPropagation()}>
                      <input type="checkbox" checked={checked.has(l.id)} onChange={() => toggle(l.id)} aria-label={`Marcar ${l.name}`} />
                    </td>
                    <td>
                      <div className="lead-name">{l.name}{l.saved && <span className="chip teal" style={{ marginLeft: 6 }}>✓ Guardado</span>}</div>
                      <div className="small faint">{l.detected_category ?? l.query_category}{l.address ? ` · ${l.address}` : ""}</div>
                    </td>
                    <td>
                      <span className={`chip ${WEB[l.website_type].chip}`} title={WEB[l.website_type].help}>{WEB[l.website_type].label}</span>
                      {l.raw_website && (
                        <div className="small">
                          <a href={l.raw_website} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>{shortUrl(l.raw_website).slice(0, 34)}</a>
                        </div>
                      )}
                    </td>
                    <td className="nowrap">{l.phone ?? <span className="faint">—</span>}</td>
                    <td className="right nowrap num">{l.rating != null ? `★ ${l.rating.toLocaleString("es-AR")}` : "—"} <span className="faint">({num(l.reviews_count)})</span></td>
                    <td className={`right num${(rep?.negative_ratio ?? 0) >= 0.15 ? " text-orange" : ""}`}>{rep?.total ? pct(rep.negative_ratio) : "—"}</td>
                    <td className="right num">{rep?.total ? pct(rep.positive_ratio) : "—"}</td>
                    <td className="right num"><strong>{l.lead_score}</strong></td>
                    <td className="right num nowrap">{l.distance_km != null ? `${l.distance_km.toLocaleString("es-AR", { maximumFractionDigits: 1 })} km` : "—"}</td>
                    <td>{l.maps_url && <a href={l.maps_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>Maps</a>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
