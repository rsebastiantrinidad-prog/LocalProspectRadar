import { useMemo, useState } from "react";

import { api, type Elsewhere, type Lead, type Quadrant, type WebsiteType } from "../api";
import { SortableHead, useSort, type Column } from "../components/sortable";
import { Alert, Card } from "../components/ui";
import { num, pct, plural } from "../format";
import { ElsewhereNotice, ListPicker, pickList, rememberList, useLists } from "../prospects/lists";
import { MessageDialog } from "../prospects/MessageDialog";
import { confidenceText, QUADRANT_ORDER, QUADRANTS, QuadrantChip, scoreTitle } from "../prospects/score";
import { WEB, WEB_ORDER } from "./web";

const COLUMNS: Column<Lead>[] = [
  { key: "name", label: "Negocio", value: (l) => l.name },
  { key: "web", label: "Web", value: (l) => WEB_ORDER.indexOf(l.website_type), title: "Sin web primero, dominio propio al final" },
  { key: "phone", label: "Teléfono", value: (l) => l.phone },
  { key: "rating", label: "Rating", value: (l) => l.rating, align: "right", firstDir: "desc" },
  { key: "complaints", label: "% quejas", value: (l) => (l.reputation?.total ? l.reputation.negative_ratio : null), align: "right", firstDir: "desc", title: "Reseñas de 1 y 2★ sobre el total" },
  { key: "recommend", label: "Recomiendan", value: (l) => (l.reputation?.total ? l.reputation.positive_ratio : null), align: "right", firstDir: "desc", title: "Reseñas de 4 y 5★ sobre el total" },
  { key: "priority", label: "Prioridad", value: (l) => l.prospect_score?.priority, align: "right", firstDir: "desc", title: "Necesidad × propensión (0 a 100): a quién llamar primero" },
  { key: "need", label: "Necesidad", value: (l) => l.prospect_score?.need, align: "right", firstDir: "desc", title: "Cuánto margen de mejora digital tiene (sin web, Maps incompleto, quejas resolubles)" },
  { key: "propensity", label: "Propensión", value: (l) => l.prospect_score?.propensity, align: "right", firstDir: "desc", title: "Qué tan probable es que compre (usa redes, responde reseñas, tiene movimiento, WhatsApp)" },
  { key: "distance", label: "Distancia", value: (l) => l.distance_km, align: "right" },
];

function shortUrl(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
}

export function ResultsTable({ runId, leads, live, selectedId, onSelect, onSaved, onOpenProspects }: {
  runId: number;
  leads: Lead[];
  live: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onSaved: (ids: string[], listId: number | null) => void;
  onOpenProspects?: () => void;
}) {
  const [web, setWeb] = useState<WebsiteType | "all">("all");
  const [text, setText] = useState("");
  const [onlyComplaints, setOnlyComplaints] = useState(false);
  const [quadrant, setQuadrant] = useState<Quadrant | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [messageFor, setMessageFor] = useState<Lead | null>(null);
  // en qué lista de Mis prospectos se guarda (se propone la última usada)
  const { lists } = useLists();
  const [target, setTarget] = useState<number | null>(null);
  const listId = target ?? pickList(lists);
  const listName = (id: number | null | undefined) => lists?.find((l) => l.id === id)?.name;
  const [elsewhere, setElsewhere] = useState<{ items: Elsewhere[]; listId: number | null }>({ items: [], listId: null });

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const l of leads) {
      c[l.website_type] = (c[l.website_type] ?? 0) + 1;
      if (l.prospect_score?.quadrant) c[l.prospect_score.quadrant] = (c[l.prospect_score.quadrant] ?? 0) + 1;
    }
    return c;
  }, [leads]);
  const hasReputation = leads.some((l) => l.reputation?.total);

  const filtered = useMemo(() => {
    const q = text.trim().toLowerCase();
    return leads
      .filter((l) => web === "all" || l.website_type === web)
      .filter((l) => !q || `${l.name} ${l.query_category} ${l.address ?? ""}`.toLowerCase().includes(q))
      .filter((l) => !onlyComplaints || (l.reputation?.negative_ratio ?? 0) >= 0.15)
      .filter((l) => !quadrant || l.prospect_score?.quadrant === quadrant);
  }, [leads, web, text, onlyComplaints, quadrant]);
  const { sorted: shown, sort, toggle: sortBy } = useSort(filtered, COLUMNS, { key: "priority", dir: "desc" });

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
      const r = await api.saveResults(runId, selected, listId);
      const savedIn = r.list_id ?? listId; // una API vieja no devuelve la lista ni los que estaban en otra
      const others = r.elsewhere ?? [];
      rememberList(savedIn);
      const already = new Set(others.map((e) => e.id));
      const here = selected.filter((id) => !already.has(id));
      onSaved(here, savedIn);
      setChecked(new Set());
      setElsewhere({ items: others, listId: savedIn });
      const where = listName(savedIn);
      setMessage(here.length
        ? { kind: "info", text: `${plural(here.length, "negocio guardado", "negocios guardados")} en Mis prospectos${where ? `, en «${where}»` : ""}.` }
        : null);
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
          {lists && lists.length > 0 && (
            <ListPicker id="results-list" label="Lista donde guardar" lists={lists} value={listId} onChange={setTarget} />
          )}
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
        {QUADRANT_ORDER.filter((k) => counts[k]).map((k) => (
          <button key={k} className={`chip ${QUADRANTS[k].chip}${quadrant === k ? " selected" : ""}`} title={QUADRANTS[k].help}
            onClick={() => setQuadrant(quadrant === k ? null : k)}>
            {QUADRANTS[k].label} · {counts[k]}
          </button>
        ))}
        <span className="spacer" />
        <input className="input" style={{ width: 220 }} placeholder="Buscar por nombre…" value={text}
          onChange={(e) => setText(e.target.value)} aria-label="Buscar por nombre" />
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
      {elsewhere.items.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <ElsewhereNotice items={elsewhere.items} target={lists?.find((l) => l.id === elsewhere.listId)}
            onMoved={(ids) => { onSaved(ids, elsewhere.listId); setElsewhere({ items: [], listId: null }); }} />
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
            <SortableHead columns={COLUMNS} sort={sort} onSort={sortBy}
              before={<th><input type="checkbox" checked={allShownChecked} onChange={toggleShown} aria-label="Marcar todos los visibles" /></th>}
              after={<th />} />
            <tbody>
              {shown.map((l) => {
                const rep = l.reputation;
                return (
                  <tr key={l.id} className={`clickable${l.id === selectedId ? " selected" : ""}`} onClick={() => onSelect(l.id)}>
                    <td onClick={(e) => e.stopPropagation()}>
                      <input type="checkbox" checked={checked.has(l.id)} onChange={() => toggle(l.id)} aria-label={`Marcar ${l.name}`} />
                    </td>
                    <td>
                      <div className="lead-name">{l.name}{l.saved && (
                        <span className="chip teal" style={{ marginLeft: 6 }}>
                          ✓ {listName(l.saved_list_id) ? `En «${listName(l.saved_list_id)}»` : "Guardado"}
                        </span>
                      )}</div>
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
                    <td className="right nowrap" title={scoreTitle(l.prospect_score)}>
                      <strong className="num">{l.prospect_score?.priority ?? "—"}</strong>
                      <div><QuadrantChip score={l.prospect_score} /></div>
                    </td>
                    <td className={`right num${(l.prospect_score?.need_confidence ?? 0) < 0.55 ? " faint" : ""}`}
                      title={l.prospect_score ? confidenceText(l.prospect_score.need_confidence) : undefined}>{l.prospect_score?.need ?? "—"}</td>
                    <td className={`right num${(l.prospect_score?.propensity_confidence ?? 0) < 0.55 ? " faint" : ""}`}
                      title={l.prospect_score ? confidenceText(l.prospect_score.propensity_confidence) : undefined}>{l.prospect_score?.propensity ?? "—"}</td>
                    <td className="right num nowrap">{l.distance_km != null ? `${l.distance_km.toLocaleString("es-AR", { maximumFractionDigits: 1 })} km` : "—"}</td>
                    <td className="nowrap">
                      <button className="btn btn-ghost btn-sm" title="Mensaje de presentación con sus datos"
                        aria-label={`Mensaje sugerido para ${l.name}`}
                        onClick={(e) => { e.stopPropagation(); setMessageFor(l); }}>Mensaje</button>
                      {l.maps_url && <a href={l.maps_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>Maps</a>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {messageFor && <MessageDialog lead={messageFor} onClose={() => setMessageFor(null)} />}
    </Card>
  );
}
