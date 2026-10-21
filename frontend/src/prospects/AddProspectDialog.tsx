import { useEffect, useRef, useState } from "react";

import { api, type Lead } from "../api";

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// Agregar un negocio puntual (el que identificás vos, por fuera de una búsqueda) pegando el link de su
// ficha de Maps. Tarda unos segundos de verdad: abre esa ficha y la lee, igual que una búsqueda.
export function AddProspectDialog({ onClose, onAdded }: {
  onClose: () => void;
  onAdded: (lead: Lead) => void;
}) {
  const [url, setUrl] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => inputRef.current?.focus(), []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => !saving && e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, saving]);

  async function add() {
    if (!url.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      onAdded(await api.importProspect(url.trim()));
    } catch (e) {
      setError(errorText(e));
    } finally {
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
              value={url} disabled={saving}
              onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && add()} />
            <span className="hint">Abre esa ficha en Maps y la lee entera (rating, reseñas, teléfono…), igual que una búsqueda. Tarda unos segundos.</span>
          </div>
          {error && <span className="field-error" role="alert">{error}</span>}
          <div className="row" style={{ gap: 8 }}>
            <button className="btn btn-primary btn-sm" disabled={!url.trim() || saving} onClick={add}>
              {saving ? "Leyendo la ficha…" : "Agregar"}
            </button>
            {saving && <span className="small faint">Puede tardar hasta medio minuto.</span>}
          </div>
        </div>
      </div>
    </>
  );
}
