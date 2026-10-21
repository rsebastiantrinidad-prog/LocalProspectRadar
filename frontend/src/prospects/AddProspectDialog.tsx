import { useEffect, useRef, useState } from "react";

import { api, type Lead, type ProspectList } from "../api";
import { ListPicker, notifyLists, pickList, rememberList } from "./lists";

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// Agregar un negocio puntual (el que identificás vos, por fuera de una búsqueda) pegando el link de su
// ficha de Maps. Tarda unos segundos de verdad: abre esa ficha y la lee, igual que una búsqueda.
export function AddProspectDialog({ lists, defaultListId = null, onClose, onAdded }: {
  lists: ProspectList[];
  defaultListId?: number | null;             // la solapa abierta, si hay
  onClose: () => void;
  onAdded: (lead: Lead) => void;
}) {
  const [url, setUrl] = useState("");
  const [listId, setListId] = useState<number | null>(() => pickList(lists, defaultListId));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Lead | null>(null); // ya estaba guardado en otra lista
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => inputRef.current?.focus(), []);
  useEffect(() => {
    if (listId == null || !lists.some((l) => l.id === listId)) setListId(pickList(lists, defaultListId));
  }, [lists, listId, defaultListId]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => !saving && e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, saving]);

  const target = lists.find((l) => l.id === listId);

  async function add() {
    if (!url.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      const lead = await api.importProspect(url.trim(), listId);
      rememberList(listId);
      notifyLists();
      if (listId != null && lead.list_id != null && lead.list_id !== listId) setFound(lead); // preguntar si moverlo
      else onAdded(lead);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSaving(false);
    }
  }

  async function moveFound() {
    if (!found || listId == null) return;
    setSaving(true);
    try {
      await api.moveProspects([found.id], listId);
      notifyLists();
      onAdded(await api.prospect(found.id));
    } catch (e) {
      setError(errorText(e));
      setSaving(false);
    }
  }

  return (
    <>
      <div className="overlay modal-overlay" onClick={() => !saving && onClose()} />
      <div className="modal" role="dialog" aria-modal="true" aria-label="Agregar prospecto">
        <div className="modal-header">
          <div className="stack" style={{ gap: 2 }}>
            <h2>Agregar prospecto</h2>
            <span className="small muted">Pegá el link de su ficha de Maps (el que copia "Compartir").</span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} disabled={saving} aria-label="Cerrar">✕</button>
        </div>
        <div className="modal-body">
          <div className="field">
            <label htmlFor="add-prospect-url">Link de Maps</label>
            <input id="add-prospect-url" ref={inputRef} className="input" placeholder="https://maps.app.goo.gl/…"
              value={url} disabled={saving || !!found}
              onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && add()} />
            <span className="hint">Abre esa ficha en Maps y la lee entera (rating, reseñas, teléfono…), igual que una búsqueda. Tarda unos segundos.</span>
          </div>
          {lists.length > 0 && (
            <div className="field">
              <label htmlFor="add-prospect-list">Guardar en</label>
              <div className="row"><ListPicker id="add-prospect-list" label="Guardar en" lists={lists} value={listId} onChange={setListId} /></div>
            </div>
          )}
          {error && <span className="field-error" role="alert">{error}</span>}
          {found ? (
            <div className="alert warning" role="status">
              <strong>{found.name}</strong> ya estaba en «{found.list_name ?? "otra lista"}»: se actualizaron sus datos.
              <div className="row" style={{ gap: 8, marginTop: 8 }}>
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={moveFound}>Moverlo a «{target?.name}»</button>
                <button className="btn btn-ghost btn-sm" disabled={saving} onClick={() => onAdded(found)}>Dejarlo en «{found.list_name}»</button>
              </div>
            </div>
          ) : (
            <div className="row" style={{ gap: 8 }}>
              <button className="btn btn-primary btn-sm" disabled={!url.trim() || saving} onClick={add}>
                {saving ? "Leyendo la ficha…" : "Agregar"}
              </button>
              {saving && <span className="small faint">Puede tardar hasta medio minuto.</span>}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
