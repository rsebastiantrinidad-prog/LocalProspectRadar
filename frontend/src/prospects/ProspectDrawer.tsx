import { useEffect, useState } from "react";

import { api, type InstagramState, type Lead, type Priority, type ProspectEvent, type ProspectList, type ProspectNote, type ProspectStatus } from "../api";
import { Alert, Spinner } from "../components/ui";
import { dateTime, num, pct } from "../format";
import { WEB } from "../search/web";
import { ContactsSection } from "./contacts";
import { addDays, dayText, FollowUpBadge, notifyFollowUps, PRIORITIES, PRIORITY_ORDER, TagsInput } from "./followup";
import { notifyLists } from "./lists";
import { MessageDialog } from "./MessageDialog";
import { removeWarning } from "./remove";
import { ScoreSection } from "./score";
import { daysSince, entryOf, stageInfo, stagesOf } from "./statuses";

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// Una nota del historial: fecha, texto y, si se corrigió, cuándo. Se puede editar en el lugar.
function NoteItem({ note, onSave }: { note: ProspectNote; onSave: (text: string) => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(note.text);
  const [saving, setSaving] = useState(false);
  async function save() {
    setSaving(true);
    try {
      await onSave(text);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }
  return (
    <li className="note" aria-label={`Nota del ${dateTime(note.created_at)}`}>
      <div className="note-head">
        <span>{dateTime(note.created_at)}</span>
        {note.updated_at && <span className="faint">· editada {dateTime(note.updated_at)}</span>}
        <span className="spacer" />
        {!editing && <button className="btn btn-ghost btn-sm" onClick={() => { setText(note.text); setEditing(true); }}>Editar</button>}
      </div>
      {editing ? (
        <div className="stack" style={{ gap: 6 }}>
          <textarea className="input textarea" rows={3} value={text} aria-label="Editar nota" onChange={(e) => setText(e.target.value)} />
          <div className="row" style={{ gap: 6 }}>
            <button className="btn btn-primary btn-sm" disabled={!text.trim() || text.trim() === note.text || saving} onClick={save}>
              {saving ? "Guardando…" : "Guardar cambios"}
            </button>
            <button className="btn btn-ghost btn-sm" onClick={() => setEditing(false)}>Cancelar</button>
          </div>
        </div>
      ) : (
        <p className="note-text">{note.text}</p>
      )}
    </li>
  );
}

// Prioridad, cuándo volver a contactarlo y tags: lo que se asigna a mano para organizar el seguimiento.
function FollowUpSection({ lead, tagSuggestions, onChange, saving }: {
  lead: Lead;
  tagSuggestions: string[];
  onChange: (body: { priority?: Priority | ""; tags?: string[]; next_contact?: string }) => void;
  saving: boolean;
}) {
  const quick = [{ label: "Mañana", days: 1 }, { label: "En 3 días", days: 3 }, { label: "En una semana", days: 7 }];
  return (
    <section className="followup-box" aria-label="Seguimiento">
      {lead.follow_up && <FollowUpBadge followUp={lead.follow_up} />}
      <div className="field">
        <span className="label" id="p-priority-label">Prioridad</span>
        <div className="segmented" role="group" aria-labelledby="p-priority-label">
          {PRIORITY_ORDER.map((p) => (
            <button key={p} type="button" className={lead.priority === p ? "on" : ""}
              aria-pressed={lead.priority === p} disabled={saving} title={lead.priority === p ? "Tocá de nuevo para quitarla" : undefined}
              onClick={() => onChange({ priority: lead.priority === p ? "" : p })}>
              <span className={`seg-sign ${PRIORITIES[p].chip}`}>{PRIORITIES[p].sign}</span> {PRIORITIES[p].label}
            </button>
          ))}
        </div>
      </div>
      <div className="field">
        <label htmlFor="p-next">Volver a contactar</label>
        <div className="row wrap" style={{ gap: 6 }}>
          <input id="p-next" className="input" type="date" value={lead.next_contact ?? ""} disabled={saving}
            onChange={(e) => onChange({ next_contact: e.target.value })} style={{ width: 160 }} />
          {quick.map((q) => (
            <button key={q.days} type="button" className="btn btn-ghost btn-sm" disabled={saving}
              onClick={() => onChange({ next_contact: addDays(q.days) })}>{q.label}</button>
          ))}
          {lead.next_contact && (
            <button type="button" className="btn btn-ghost btn-sm" disabled={saving} onClick={() => onChange({ next_contact: "" })}>Quitar fecha</button>
          )}
        </div>
        <span className="hint">
          {!lead.next_contact
            ? "Sin fecha, avisa cuando pasan más de 48 h sin una nota."
            : lead.next_contact > addDays(0)
              ? `Te avisa ${dayText(lead.next_contact)}; hasta entonces no se marca "sin novedades".`
              : `Agendado para ${dayText(lead.next_contact)}. Anotá cómo te fue o elegí otra fecha.`}
        </span>
      </div>
      <div className="field">
        <label htmlFor="p-tags">Tags</label>
        <TagsInput value={lead.tags ?? []} suggestions={tagSuggestions} disabled={saving} onChange={(tags) => onChange({ tags })} />
      </div>
    </section>
  );
}

// Ficha de un prospecto: contacto, estado, seguimiento, notas (con fecha, editables) e historial.
export function ProspectDrawer({ lead, onClose, onMove, onSaved, onRemoved, tagSuggestions = [], lists = [] }: {
  lead: Lead;
  onClose: () => void;
  onMove: (id: string, status: ProspectStatus) => Promise<void>;
  onSaved: (lead: Lead) => void;
  onRemoved: (id: string) => void;
  tagSuggestions?: string[];
  lists?: ProspectList[];
}) {
  const [draft, setDraft] = useState("");
  const [notes, setNotes] = useState<ProspectNote[] | null>(null);
  const [events, setEvents] = useState<ProspectEvent[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [savingSignal, setSavingSignal] = useState(false);
  const [savingMeta, setSavingMeta] = useState(false);
  const [messageOpen, setMessageOpen] = useState(false);
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const stages = stagesOf(lists.find((l) => l.id === lead.list_id)); // las columnas de su lista
  const status = lead.status ?? entryOf(stages).key;
  const missing = !stages.some((s) => s.key === status); // un estado cuya columna ya no está en la lista

  useEffect(() => {
    setDraft("");
    setMessage(null);
    let alive = true;
    setNotes(null);
    api.prospectNotes(lead.id).then((n) => alive && setNotes(n)).catch(() => alive && setNotes([]));
    return () => { alive = false; };
  }, [lead.id]); // solo al cambiar de prospecto: no pisar lo que se está escribiendo

  useEffect(() => {
    let alive = true;
    api.prospectEvents(lead.id).then((e) => alive && setEvents(e)).catch(() => alive && setEvents([]));
    return () => { alive = false; };
  }, [lead.id, lead.status, lead.list_id]); // mover de lista también queda en el historial

  useEffect(() => {
    // con el mensaje sugerido abierto, Escape cierra solo el mensaje
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !document.querySelector(".modal") && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // la tarjeta del tablero muestra la última nota y cuándo fue; después se pide el prospecto de nuevo porque
  // una nota cambia el aviso de seguimiento
  function publish(list: ProspectNote[]) {
    setNotes(list);
    const last = list[0];
    onSaved({ ...lead, note: last?.text ?? null, note_at: last ? last.updated_at ?? last.created_at : null, notes_count: list.length });
    api.prospect(lead.id).then(onSaved).catch(() => undefined).finally(notifyFollowUps);
  }

  async function saveMeta(body: { priority?: Priority | ""; tags?: string[]; next_contact?: string }) {
    setSavingMeta(true);
    setMessage(null);
    try {
      onSaved(await api.updateProspect(lead.id, body));
      notifyFollowUps();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setSavingMeta(false);
    }
  }

  async function logMessage(text: string) {
    const note = await api.addNote(lead.id, text);
    publish([note, ...(notes ?? [])]);
  }

  async function addNote() {
    setSaving(true);
    setMessage(null);
    try {
      const note = await api.addNote(lead.id, draft);
      publish([note, ...(notes ?? [])]);
      setDraft("");
      setMessage({ kind: "info", text: "Nota agregada." });
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setSaving(false);
    }
  }

  async function editNote(id: number, text: string) {
    setMessage(null);
    try {
      const note = await api.editNote(lead.id, id, text);
      publish((notes ?? []).map((n) => (n.id === id ? note : n)));
      setMessage({ kind: "info", text: "Nota editada." });
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
      throw e;
    }
  }

  // pasa a otra lista con todo lo suyo (estado, notas, seguimiento)
  async function moveToList(listId: number) {
    setMessage(null);
    try {
      await api.moveProspects([lead.id], listId);
      onSaved(await api.prospect(lead.id));
      notifyLists();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    }
  }

  async function setInstagram(value: InstagramState | "") {
    setSavingSignal(true);
    setMessage(null);
    try {
      onSaved(await api.updateProspect(lead.id, { instagram: value }));
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setSavingSignal(false);
    }
  }

  async function remove() {
    if (!window.confirm(removeWarning(lead))) return;
    try {
      await api.removeProspects([lead.id]);
      onRemoved(lead.id);
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    }
  }

  const rep = lead.reputation;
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
            <button className="btn btn-ghost btn-sm" onClick={() => setMessageOpen(true)}>Mensaje sugerido</button>
          </div>

          <div className="facts">
            <div><span className="muted">Web</span><span className={`chip ${WEB[lead.website_type].chip}`}>{WEB[lead.website_type].label}</span></div>
            <div><span className="muted">Rating</span><span>{lead.rating != null ? `★ ${lead.rating.toLocaleString("es-AR")} (${num(lead.reviews_count)})` : "—"}</span></div>
            <div><span className="muted">% de quejas</span><span>{rep?.total ? pct(rep.negative_ratio) : "—"}</span></div>
            <div><span className="muted">Teléfono</span><span>{lead.phone ?? "—"}</span></div>
          </div>

          <ContactsSection lead={lead} onSaved={onSaved} />

          <ScoreSection lead={lead} onInstagram={setInstagram} saving={savingSignal} />

          <div className="field">
            <label htmlFor="p-status">Estado</label>
            <select id="p-status" className="select" value={status}
              onChange={(e) => onMove(lead.id, e.target.value as ProspectStatus).catch((err) => setMessage({ kind: "error", text: errorText(err) }))}>
              {missing && <option value={status}>{stageInfo(status, stages).label}</option>}
              {stages.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
            </select>
            {lead.status_updated_at && <span className="hint">En esta columna {daysSince(lead.status_updated_at)}.</span>}
          </div>

          {lists.length > 1 && (
            <div className="field">
              <label htmlFor="p-list">Lista</label>
              <select id="p-list" className="select" value={lead.list_id ?? ""} onChange={(e) => moveToList(Number(e.target.value))}>
                {lists.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </select>
              <span className="hint">Se mueve con sus notas y seguimiento. Si esa lista no tiene su columna, queda en la de entrada.</span>
            </div>
          )}

          <FollowUpSection lead={lead} tagSuggestions={tagSuggestions} onChange={saveMeta} saving={savingMeta} />

          <div className="field">
            <label htmlFor="p-note">Nueva nota</label>
            <textarea id="p-note" className="input textarea" rows={3} value={draft} placeholder="Con quién hablaste, qué le ofreciste, cuándo volver a llamar…"
              onChange={(e) => setDraft(e.target.value)} />
            <div className="row">
              <button className="btn btn-primary btn-sm" disabled={!draft.trim() || saving} onClick={addNote}>{saving ? "Guardando…" : "Agregar nota"}</button>
              <span className="small faint">Queda en el historial con la fecha de hoy.</span>
            </div>
          </div>
          {message && <Alert kind={message.kind}>{message.text}</Alert>}

          <div className="field">
            <span className="label">Notas{notes?.length ? ` · ${notes.length}` : ""}</span>
            {notes == null ? <Spinner /> : notes.length === 0 ? <span className="small faint">Todavía no hay notas.</span> : (
              <ol className="notes">
                {notes.map((n) => <NoteItem key={n.id} note={n} onSave={(text) => editNote(n.id, text)} />)}
              </ol>
            )}
          </div>

          <div className="field">
            <span className="label">Historial</span>
            {events == null ? <Spinner /> : events.length === 0 ? <span className="small faint">Sin cambios registrados.</span> : (
              <ol className="timeline">
                {events.map((ev, i) => (
                  <li key={`${ev.at}-${i}`}>
                    <i style={{ background: stageInfo(ev.status, stages).color }} />
                    <span><strong>{stageInfo(ev.status, stages).label}</strong> · <span className="faint">{dateTime(ev.at)}</span></span>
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
      {messageOpen && (
        <MessageDialog lead={lead} onClose={() => setMessageOpen(false)} onLog={logMessage}
          templates={lists.find((l) => l.id === lead.list_id)?.templates ?? []} />
      )}
    </>
  );
}
