import { useEffect, useState } from "react";

import { api, type Lead, type ProspectEvent, type ProspectStatus } from "../api";
import { Alert, Spinner } from "../components/ui";
import { dateTime, num, pct } from "../format";
import { WEB } from "../search/web";
import { daysSince, STATUS_BY_KEY, STATUSES } from "./statuses";

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// Ficha de un prospecto: contacto, estado, nota e historial.
export function ProspectDrawer({ lead, onClose, onMove, onSaved, onRemoved }: {
  lead: Lead;
  onClose: () => void;
  onMove: (id: string, status: ProspectStatus) => Promise<void>;
  onSaved: (lead: Lead) => void;
  onRemoved: (id: string) => void;
}) {
  const [note, setNote] = useState(lead.note ?? "");
  const [events, setEvents] = useState<ProspectEvent[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const status = lead.status ?? "pendiente";

  useEffect(() => {
    setNote(lead.note ?? "");
    setMessage(null);
  }, [lead.id]); // solo al cambiar de prospecto: no pisar lo que se está escribiendo

  useEffect(() => {
    let alive = true;
    api.prospectEvents(lead.id).then((e) => alive && setEvents(e)).catch(() => alive && setEvents([]));
    return () => { alive = false; };
  }, [lead.id, lead.status]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function saveNote() {
    setSaving(true);
    setMessage(null);
    try {
      onSaved(await api.updateProspect(lead.id, { note }));
      setMessage({ kind: "info", text: "Nota guardada." });
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (!window.confirm(`¿Quitar "${lead.name}" de Mis prospectos? Sigue disponible en la búsqueda donde apareció.`)) return;
    try {
      await api.removeProspects([lead.id]);
      onRemoved(lead.id);
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    }
  }

  const rep = lead.reputation;
  const noteChanged = note.trim() !== (lead.note ?? "");
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Prospecto: ${lead.name}`}>
        <div className="drawer-header">
          <div className="stack" style={{ gap: 4 }}>
            <span className="small muted">{lead.detected_category ?? lead.query_category}</span>
            <h2>{lead.name}</h2>
            {lead.address && <span className="small muted">{lead.address}</span>}
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} aria-label="Cerrar">✕</button>
        </div>
        <div className="drawer-body">
          <div className="row wrap">
            {lead.phone && <a className="btn btn-secondary btn-sm" href={`tel:${lead.phone.replace(/\s+/g, "")}`}>Llamar · {lead.phone}</a>}
            {lead.maps_url && <a className="btn btn-ghost btn-sm" href={lead.maps_url} target="_blank" rel="noreferrer">Ver en Maps</a>}
            {lead.raw_website && <a className="btn btn-ghost btn-sm" href={lead.raw_website} target="_blank" rel="noreferrer">Abrir su web</a>}
          </div>

          <div className="facts">
            <div><span className="muted">Web</span><span className={`chip ${WEB[lead.website_type].chip}`}>{WEB[lead.website_type].label}</span></div>
            <div><span className="muted">Rating</span><span>{lead.rating != null ? `★ ${lead.rating.toLocaleString("es-AR")} (${num(lead.reviews_count)})` : "—"}</span></div>
            <div><span className="muted">% de quejas</span><span>{rep?.total ? pct(rep.negative_ratio) : "—"}</span></div>
            <div><span className="muted">Puntaje</span><span>{lead.lead_score}</span></div>
          </div>

          <div className="field">
            <label htmlFor="p-status">Estado</label>
            <select id="p-status" className="select" value={status}
              onChange={(e) => onMove(lead.id, e.target.value as ProspectStatus).catch((err) => setMessage({ kind: "error", text: errorText(err) }))}>
              {STATUSES.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
            </select>
            {lead.status_updated_at && <span className="hint">En esta columna {daysSince(lead.status_updated_at)}.</span>}
          </div>

          <div className="field">
            <label htmlFor="p-note">Nota</label>
            <textarea id="p-note" className="input textarea" rows={4} value={note} placeholder="Con quién hablaste, qué le ofreciste, cuándo volver a llamar…"
              onChange={(e) => setNote(e.target.value)} />
            <div className="row">
              <button className="btn btn-primary btn-sm" disabled={!noteChanged || saving} onClick={saveNote}>{saving ? "Guardando…" : "Guardar nota"}</button>
            </div>
          </div>
          {message && <Alert kind={message.kind}>{message.text}</Alert>}

          <div className="field">
            <span className="label">Historial</span>
            {events == null ? <Spinner /> : events.length === 0 ? <span className="small faint">Sin cambios registrados.</span> : (
              <ol className="timeline">
                {events.map((ev, i) => (
                  <li key={`${ev.at}-${i}`}>
                    <i style={{ background: STATUS_BY_KEY[ev.status]?.color }} />
                    <span><strong>{STATUS_BY_KEY[ev.status]?.label ?? ev.status}</strong> · <span className="faint">{dateTime(ev.at)}</span></span>
                    {ev.detail && !ev.detail.startsWith("Antes:") && <span className="small muted">{ev.detail}</span>}
                  </li>
                ))}
              </ol>
            )}
          </div>

          <div className="drawer-footer">
            <button className="btn btn-danger btn-sm" onClick={remove}>Quitar de Mis prospectos</button>
          </div>
        </div>
      </aside>
    </>
  );
}
