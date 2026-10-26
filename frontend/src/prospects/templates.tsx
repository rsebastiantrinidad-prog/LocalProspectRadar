import { useRef, useState } from "react";

import { api, type Lead, type ListTemplate, type ProspectList, type TemplateChannel, type TemplateDraft } from "../api";
import { plural } from "../format";
import { notifyLists, useEscape } from "./lists";
import { rubro, shortName, type Sender } from "./message";

// Mensajes guardados de cada lista (plantillas para WhatsApp o mail). El texto lleva {variables} que se completan con
// los datos de cada prospecto al usarlo desde su ficha (Mensaje sugerido → De la lista).

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export const CHANNELS: Record<TemplateChannel, string> = { whatsapp: "WhatsApp", email: "Mail", both: "WhatsApp y mail" };

export const VARIABLES: { key: string; help: string }[] = [
  { key: "nombre", help: "el nombre del negocio, como lo diría una persona" },
  { key: "rubro", help: "su rubro, en minúscula (ferretería, clínica dental)" },
  { key: "direccion", help: "su dirección" },
  { key: "rating", help: "sus estrellas en Google (4,8)" },
  { key: "reseñas", help: "cuántas reseñas tiene" },
  { key: "propuesta", help: "el link de tu propuesta" },
  { key: "mi_nombre", help: "tu nombre" },
  { key: "mi_empresa", help: "tu empresa" },
];

const ALIASES: Record<string, string> = { resenas: "reseñas", reseña: "reseñas", dirección: "direccion" };

function values(lead: Lead, sender: Sender): Record<string, string> {
  return {
    nombre: shortName(lead.name),
    rubro: rubro(lead).toLowerCase(),
    direccion: lead.address ?? "",
    rating: lead.rating != null ? lead.rating.toLocaleString("es-AR") : "",
    "reseñas": lead.reviews_count ? String(lead.reviews_count) : "",
    propuesta: sender.proposalUrl.trim(),
    mi_nombre: sender.name.trim(),
    mi_empresa: sender.company.trim(),
  };
}

/** Completa las {variables} con los datos del prospecto. Las que no tienen dato o no existen quedan escritas tal cual
 * (así se ven) y se avisan. */
export function fillTemplate(text: string, lead: Lead, sender: Sender): { text: string; missing: string[]; unknown: string[] } {
  const data = values(lead, sender);
  const missing = new Set<string>(), unknown = new Set<string>();
  const out = text.replace(/\{([\p{L}_]+)\}/gu, (whole, raw: string) => {
    const key = ALIASES[raw.toLowerCase()] ?? raw.toLowerCase();
    if (!(key in data)) {
      unknown.add(raw);
      return whole;
    }
    if (!data[key]) {
      missing.add(key);
      return whole;
    }
    return data[key];
  });
  return { text: out, missing: [...missing], unknown: [...unknown] };
}

// --------------------------------------------------------------------------- editar uno

function TemplateForm({ initial, busy, onSave, onCancel, onDelete }: {
  initial: TemplateDraft;
  busy: boolean;
  onSave: (draft: TemplateDraft) => void;
  onCancel: () => void;
  onDelete?: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const body = useRef<HTMLTextAreaElement>(null);
  const set = (patch: Partial<TemplateDraft>) => setDraft((d) => ({ ...d, ...patch }));

  function insert(variable: string) {
    const el = body.current;
    const token = `{${variable}}`;
    const start = el?.selectionStart ?? draft.body.length, end = el?.selectionEnd ?? draft.body.length;
    set({ body: draft.body.slice(0, start) + token + draft.body.slice(end) });
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(start + token.length, start + token.length);
    });
  }

  const ok = draft.name.trim() && draft.body.trim();
  return (
    <div className="stack" style={{ gap: 10 }} role="group" aria-label="Editar mensaje">
      <div className="row" style={{ gap: 8 }}>
        <div className="field" style={{ flex: 1 }}>
          <label htmlFor="t-name">Nombre</label>
          <input id="t-name" className="input" maxLength={60} value={draft.name} disabled={busy} placeholder="Primer contacto, Recordatorio…"
            onChange={(e) => set({ name: e.target.value })} />
        </div>
        <div className="field">
          <label htmlFor="t-channel">Para</label>
          <select id="t-channel" className="select" value={draft.channel} disabled={busy}
            onChange={(e) => set({ channel: e.target.value as TemplateChannel })}>
            {(Object.keys(CHANNELS) as TemplateChannel[]).map((c) => <option key={c} value={c}>{CHANNELS[c]}</option>)}
          </select>
        </div>
      </div>
      {draft.channel !== "whatsapp" && (
        <div className="field">
          <label htmlFor="t-subject">Asunto del mail</label>
          <input id="t-subject" className="input" maxLength={150} value={draft.subject} disabled={busy}
            placeholder="Una idea para {nombre}" onChange={(e) => set({ subject: e.target.value })} />
        </div>
      )}
      <div className="field">
        <label htmlFor="t-body">Mensaje</label>
        <textarea id="t-body" ref={body} className="input textarea" rows={9} maxLength={4000} value={draft.body} disabled={busy}
          placeholder={"Hola {nombre}! Soy {mi_nombre}, de {mi_empresa}.\n…"} onChange={(e) => set({ body: e.target.value })} />
        <div className="row wrap" style={{ gap: 4 }} aria-label="Datos del prospecto">
          <span className="small faint">Insertar:</span>
          {VARIABLES.map((v) => (
            <button key={v.key} type="button" className="chip template-var" title={v.help} disabled={busy}
              onClick={() => insert(v.key)}>{`{${v.key}}`}</button>
          ))}
          <span className="spacer" />
          <span className="small faint">{draft.body.length} / 4000</span>
        </div>
      </div>
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn btn-primary btn-sm" disabled={!ok || busy} onClick={() => onSave(draft)}>
          {busy ? "Guardando…" : "Guardar mensaje"}
        </button>
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancelar</button>
        <span className="spacer" />
        {onDelete && <button type="button" className="btn btn-danger btn-sm" disabled={busy} onClick={onDelete}>Borrar mensaje</button>}
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------- copiar de otra lista

function CopyPanel({ list, lists, busy, onCopy, onCancel }: {
  list: ProspectList;
  lists: ProspectList[];
  busy: boolean;
  onCopy: (fromId: number, ids: number[]) => void;
  onCancel: () => void;
}) {
  const sources = lists.filter((l) => l.id !== list.id && (l.templates?.length ?? 0) > 0);
  const [fromId, setFromId] = useState<number | null>(sources[0]?.id ?? null);
  const from = sources.find((l) => l.id === fromId);
  const [chosen, setChosen] = useState<Set<number>>(() => new Set(from?.templates?.map((t) => t.id)));

  function pick(id: number) {
    setFromId(id);
    setChosen(new Set(sources.find((l) => l.id === id)?.templates?.map((t) => t.id)));
  }

  if (!sources.length) {
    return (
      <div className="contact-paste" role="group" aria-label="Copiar de otra lista">
        <span className="small">Ninguna otra lista tiene mensajes guardados todavía.</span>
        <span className="row"><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cerrar</button></span>
      </div>
    );
  }
  return (
    <div className="contact-paste" role="group" aria-label="Copiar de otra lista">
      <label className="small" htmlFor="t-from">Copiar mensajes de</label>
      <select id="t-from" className="select select-sm" value={fromId ?? ""} disabled={busy} onChange={(e) => pick(Number(e.target.value))}>
        {sources.map((l) => <option key={l.id} value={l.id}>{l.name} · {plural(l.templates!.length, "mensaje", "mensajes")}</option>)}
      </select>
      <ul className="contact-found">
        {from?.templates?.map((t) => (
          <li key={t.id}>
            <label className="check small">
              <input type="checkbox" checked={chosen.has(t.id)} disabled={busy} onChange={(e) => setChosen((prev) => {
                const next = new Set(prev);
                if (e.target.checked) next.add(t.id); else next.delete(t.id);
                return next;
              })} />
              <span>{t.name}</span>
              <span className="faint">{CHANNELS[t.channel]}</span>
            </label>
          </li>
        ))}
      </ul>
      <span className="row" style={{ gap: 6 }}>
        <button type="button" className="btn btn-primary btn-sm" disabled={!chosen.size || busy} onClick={() => onCopy(fromId!, [...chosen])}>
          {busy ? "Copiando…" : `Copiar ${chosen.size}`}
        </button>
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancelar</button>
      </span>
    </div>
  );
}

// --------------------------------------------------------------------------- el panel

const EMPTY: TemplateDraft = { name: "", channel: "whatsapp", subject: "", body: "" };

export function TemplatesDialog({ list, lists, onClose }: { list: ProspectList; lists: ProspectList[]; onClose: () => void }) {
  const [templates, setTemplates] = useState<ListTemplate[]>(list.templates ?? []);
  const [editing, setEditing] = useState<ListTemplate | "new" | null>(null);
  const [copying, setCopying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  useEscape(onClose, busy);

  async function run(action: () => Promise<ProspectList>, done?: string): Promise<boolean> {
    setBusy(true);
    setNote(null);
    try {
      const updated = await action();
      setTemplates(updated.templates ?? []);
      notifyLists();
      if (done) setNote({ kind: "info", text: done });
      return true;
    } catch (e) {
      setNote({ kind: "error", text: errorText(e) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function save(draft: TemplateDraft) {
    const body = { ...draft, name: draft.name.trim(), subject: draft.channel === "whatsapp" ? "" : draft.subject.trim() };
    const ok = editing === "new"
      ? await run(() => api.createTemplate(list.id, body), "Mensaje guardado.")
      : await run(() => api.updateTemplate(list.id, (editing as ListTemplate).id, body), "Mensaje guardado.");
    if (ok) setEditing(null);
  }

  async function remove(t: ListTemplate) {
    if (!window.confirm(`¿Borrar el mensaje «${t.name}»?`)) return;
    if (await run(() => api.deleteTemplate(list.id, t.id), "Mensaje borrado.")) setEditing(null);
  }

  function move(index: number, delta: -1 | 1) {
    const ids = templates.map((t) => t.id);
    [ids[index], ids[index + delta]] = [ids[index + delta], ids[index]];
    run(() => api.reorderTemplates(list.id, ids));
  }

  async function copy(fromId: number, ids: number[]) {
    setBusy(true);
    setNote(null);
    try {
      const r = await api.copyTemplates(list.id, fromId, ids);
      setTemplates(r.list.templates ?? []);
      notifyLists();
      setCopying(false);
      setNote({ kind: "info", text: `${r.copied === 1 ? "Se copió 1 mensaje" : `Se copiaron ${r.copied} mensajes`}${r.skipped ? ` (${r.skipped} ya estaba${r.skipped === 1 ? "" : "n"} igual)` : ""}.` });
    } catch (e) {
      setNote({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="overlay modal-overlay" onClick={() => !busy && onClose()} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={`Mensajes de ${list.name}`}>
        <div className="modal-header">
          <div className="stack" style={{ gap: 2 }}>
            <h2>Mensajes de «{list.name}»</h2>
            <span className="small muted">
              Para WhatsApp o mail. Se usan desde la ficha de cada prospecto: «Mensaje sugerido» → «De la lista», con sus datos ya puestos.
            </span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} disabled={busy} aria-label="Cerrar">✕</button>
        </div>
        <div className="modal-body">
          {editing ? (
            <TemplateForm busy={busy} onCancel={() => setEditing(null)} onSave={save}
              initial={editing === "new" ? EMPTY : { name: editing.name, channel: editing.channel, subject: editing.subject ?? "", body: editing.body }}
              onDelete={editing !== "new" ? () => remove(editing) : undefined} />
          ) : (
            <>
              {templates.length === 0 ? (
                <p className="small faint">Todavía no hay mensajes guardados en esta lista.</p>
              ) : (
                <ol className="stage-list" aria-label="Mensajes guardados">
                  {templates.map((t, i) => (
                    <li key={t.id} className="stage-row" aria-label={`Mensaje ${t.name}`}>
                      <div className="stage-line">
                        <span className="stage-arrows">
                          <button type="button" className="btn btn-ghost btn-xs" disabled={busy || i === 0} onClick={() => move(i, -1)}
                            aria-label={`Subir ${t.name}`}>↑</button>
                          <button type="button" className="btn btn-ghost btn-xs" disabled={busy || i === templates.length - 1}
                            onClick={() => move(i, 1)} aria-label={`Bajar ${t.name}`}>↓</button>
                        </span>
                        <span className="template-title">
                          <strong>{t.name}</strong>
                          <span className="small faint template-preview">{t.body.split("\n")[0]}</span>
                        </span>
                        <span className="chip">{CHANNELS[t.channel]}</span>
                        <button type="button" className="btn btn-ghost btn-xs" disabled={busy} onClick={() => setEditing(t)}
                          aria-label={`Editar ${t.name}`}>Editar</button>
                      </div>
                    </li>
                  ))}
                </ol>
              )}
              {copying ? (
                <CopyPanel list={list} lists={lists} busy={busy} onCopy={copy} onCancel={() => setCopying(false)} />
              ) : (
                <div className="row" style={{ gap: 8 }}>
                  <button type="button" className="btn btn-primary btn-sm" disabled={busy || templates.length >= 20}
                    onClick={() => { setNote(null); setEditing("new"); }}>＋ Nuevo mensaje</button>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                    onClick={() => { setNote(null); setCopying(true); }}>Copiar de otra lista</button>
                </div>
              )}
            </>
          )}
          {note && <span className={note.kind === "error" ? "field-error" : "small muted"} role={note.kind === "error" ? "alert" : "status"}>{note.text}</span>}
        </div>
      </div>
    </>
  );
}
