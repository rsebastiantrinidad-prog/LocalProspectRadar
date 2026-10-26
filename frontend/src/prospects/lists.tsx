import { useCallback, useEffect, useRef, useState } from "react";

import { api, type Elsewhere, type ProspectList } from "../api";
import { plural } from "../format";

// Listas (solapas) de Mis prospectos. Cada prospecto está en una sola; se puede mover con todo lo suyo.

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

const LAST_LIST = "lpr.lastList";

/** La última lista que miraste o en la que guardaste: es la que se propone al guardar. */
export function lastListId(): number | null {
  try {
    const value = Number(localStorage.getItem(LAST_LIST));
    return Number.isInteger(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}

export function rememberList(id: number | null | undefined): void {
  if (!id) return;
  try { localStorage.setItem(LAST_LIST, String(id)); } catch { /* sin almacenamiento */ }
}

/** La lista a proponer: la preferida si existe, si no la última usada, si no la primera. */
export function pickList(lists: ProspectList[] | null, preferred?: number | null): number | null {
  if (!lists?.length) return null;
  for (const id of [preferred, lastListId()]) if (id != null && lists.some((l) => l.id === id)) return id;
  return lists[0].id;
}

// Cuando se crea, edita o borra una lista, todas las pantallas que las muestran se recargan.
const LISTS_CHANGED = "lpr:lists-changed";
export function notifyLists(): void {
  window.dispatchEvent(new Event(LISTS_CHANGED));
}

export function useLists() {
  const [lists, setLists] = useState<ProspectList[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    try {
      const fresh = await api.lists();
      setLists(fresh);
      setError(null);
      return fresh;
    } catch (e) {
      setError(errorText(e));
      return null;
    }
  }, []);
  useEffect(() => {
    reload();
    const onChange = () => { reload(); };
    window.addEventListener(LISTS_CHANGED, onChange);
    return () => window.removeEventListener(LISTS_CHANGED, onChange);
  }, [reload]);
  return { lists, error, reload };
}

export function useEscape(onClose: () => void, disabled = false) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => !disabled && e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, disabled]);
}

// --------------------------------------------------------------------------- crear / editar

export function ListDialog({ list, onClose, onSaved, onDelete }: {
  list?: ProspectList;                       // sin lista = crear una nueva
  onClose: () => void;
  onSaved: (list: ProspectList) => void;
  onDelete?: () => void;                     // editar: abre el borrado
}) {
  const [name, setName] = useState(list?.name ?? "");
  const [description, setDescription] = useState(list?.description ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  useEffect(() => nameRef.current?.focus(), []);
  useEscape(onClose, saving);

  async function save() {
    if (!name.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      const saved = list
        ? await api.updateList(list.id, { name: name.trim(), description: description.trim() })
        : await api.createList(name.trim(), description.trim());
      notifyLists();
      onSaved(saved);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSaving(false);
    }
  }

  const title = list ? "Editar lista" : "Nueva lista";
  return (
    <>
      <div className="overlay modal-overlay" onClick={() => !saving && onClose()} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-header">
          <div className="stack" style={{ gap: 2 }}>
            <h2>{title}</h2>
            <span className="small muted">
              Por ejemplo, una zona o un rubro: "Córdoba Norte", "Estudios jurídicos".
              {!list && " Arranca con las columnas de siempre; después las cambiás desde «Columnas»."}
            </span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} disabled={saving} aria-label="Cerrar">✕</button>
        </div>
        <div className="modal-body">
          <div className="field">
            <label htmlFor="list-name">Nombre</label>
            <input id="list-name" ref={nameRef} className="input" maxLength={60} value={name} disabled={saving}
              onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && save()} />
          </div>
          <div className="field">
            <label htmlFor="list-description">Descripción <span className="faint">(opcional)</span></label>
            <textarea id="list-description" className="input textarea" rows={3} maxLength={1000} value={description}
              disabled={saving} onChange={(e) => setDescription(e.target.value)} />
          </div>
          {error && <span className="field-error" role="alert">{error}</span>}
          <div className="row" style={{ gap: 8 }}>
            <button className="btn btn-primary btn-sm" disabled={!name.trim() || saving} onClick={save}>
              {saving ? "Guardando…" : list ? "Guardar cambios" : "Crear lista"}
            </button>
            <span className="spacer" />
            {list && onDelete && (
              <button className="btn btn-danger btn-sm" disabled={saving} onClick={onDelete}>Borrar lista…</button>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

// --------------------------------------------------------------------------- borrar

export function DeleteListDialog({ list, lists, count, onClose, onDeleted }: {
  list: ProspectList;
  lists: ProspectList[];
  count: number;                             // cuántos prospectos tiene ahora
  onClose: () => void;
  onDeleted: (result: { moved: number; deleted: number; moveTo: number | null }) => void;
}) {
  const others = lists.filter((l) => l.id !== list.id);
  const [mode, setMode] = useState<"move" | "delete">("move");
  const [moveTo, setMoveTo] = useState<number | null>(others[0]?.id ?? null);
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEscape(onClose, saving);

  const canDelete = others.length > 0 && (count === 0 || (mode === "move" ? moveTo != null : confirmed));

  async function remove() {
    if (!canDelete || saving) return;
    setSaving(true);
    setError(null);
    try {
      const opts = count === 0 ? { delete_prospects: false } : mode === "move" ? { move_to: moveTo! } : { delete_prospects: true };
      const result = await api.deleteList(list.id, opts);
      notifyLists();
      onDeleted({ ...result, moveTo: count && mode === "move" ? moveTo : null });
    } catch (e) {
      setError(errorText(e));
      setSaving(false);
    }
  }

  return (
    <>
      <div className="overlay modal-overlay" onClick={() => !saving && onClose()} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={`Borrar la lista ${list.name}`}>
        <div className="modal-header">
          <h2>Borrar «{list.name}»</h2>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} disabled={saving} aria-label="Cerrar">✕</button>
        </div>
        <div className="modal-body">
          {others.length === 0 ? (
            <p className="small">Es la única lista: no se puede borrar. Creá otra primero si querés reemplazarla.</p>
          ) : count === 0 ? (
            <p className="small">La lista está vacía.</p>
          ) : (
            <div className="stack" style={{ gap: 10 }} role="radiogroup" aria-label="Qué pasa con sus prospectos">
              <p className="small" style={{ margin: 0 }}>Tiene {plural(count, "prospecto", "prospectos")}. ¿Qué hacemos con {count === 1 ? "él" : "ellos"}?</p>
              <label className="check small quote-option">
                <input type="radio" name="delete-mode" checked={mode === "move"} onChange={() => setMode("move")} />
                <span>
                  Pasarlos a
                  {" "}
                  <select className="select" aria-label="Lista de destino" value={moveTo ?? ""} disabled={mode !== "move"}
                    onChange={(e) => setMoveTo(Number(e.target.value))}>
                    {others.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                  </select>
                  <span className="faint"> (con sus notas e historial; si esa lista no tiene su columna, quedan en la de entrada)</span>
                </span>
              </label>
              <label className="check small quote-option">
                <input type="radio" name="delete-mode" checked={mode === "delete"} onChange={() => setMode("delete")} />
                <span>Borrarlos junto con la lista</span>
              </label>
              {mode === "delete" && (
                <label className="check small quote-option text-orange">
                  <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                  <span>Entiendo que se borran {plural(count, "prospecto", "prospectos")} con sus notas e historial, y que no se puede deshacer.</span>
                </label>
              )}
            </div>
          )}
          {error && <span className="field-error" role="alert">{error}</span>}
          <div className="row" style={{ gap: 8 }}>
            <button className="btn btn-danger btn-sm" disabled={!canDelete || saving} onClick={remove}>
              {saving ? "Borrando…" : "Borrar lista"}
            </button>
            <button className="btn btn-ghost btn-sm" disabled={saving} onClick={onClose}>Cancelar</button>
          </div>
        </div>
      </div>
    </>
  );
}

// --------------------------------------------------------------------------- elegir lista al guardar

/** Desplegable de listas con "＋ Nueva lista…" al final (la crea y la deja elegida). */
export function ListPicker({ lists, value, onChange, id = "list-picker", label = "Lista" }: {
  lists: ProspectList[];
  value: number | null;
  onChange: (id: number) => void;
  id?: string;
  label?: string;
}) {
  const [creating, setCreating] = useState(false);
  return (
    <>
      <select id={id} className="select select-sm" aria-label={label} value={value ?? ""}
        onChange={(e) => (e.target.value === "__new" ? setCreating(true) : onChange(Number(e.target.value)))}>
        {lists.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        <option value="__new">＋ Nueva lista…</option>
      </select>
      {creating && (
        <ListDialog onClose={() => setCreating(false)} onSaved={(l) => { setCreating(false); onChange(l.id); }} />
      )}
    </>
  );
}

/** Aviso cuando algunos ya estaban en otra lista: no se mudaron, se ofrece moverlos. */
export function ElsewhereNotice({ items, target, onMoved }: {
  items: Elsewhere[];
  target: ProspectList | undefined;
  onMoved: (ids: string[]) => void;
}) {
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!items.length || !target) return null;
  const where = [...new Set(items.map((i) => i.list_name ?? "otra lista"))].map((n) => `«${n}»`).join(", ");
  const names = items.slice(0, 3).map((i) => i.name).join(", ") + (items.length > 3 ? ` y ${items.length - 3} más` : "");

  async function move() {
    setMoving(true);
    setError(null);
    try {
      await api.moveProspects(items.map((i) => i.id), target!.id);
      notifyLists();
      onMoved(items.map((i) => i.id));
    } catch (e) {
      setError(errorText(e));
      setMoving(false);
    }
  }

  return (
    <div className="alert warning" role="status">
      {items.length === 1 ? `${names} ya estaba en ${where}` : `${names} ya estaban en ${where}`}: se actualizaron sus datos sin
      moverlos.{" "}
      <button className="link-btn" disabled={moving} onClick={move}>
        {moving ? "Moviendo…" : `Moverl${items.length === 1 ? "o" : "os"} a «${target.name}»`}
      </button>
      {error && <span className="field-error"> {error}</span>}
    </div>
  );
}
