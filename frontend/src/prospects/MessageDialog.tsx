import { useEffect, useState } from "react";

import type { Lead } from "../api";
import { WEB } from "../search/web";
import { DEFAULT_SENDER, displayName, ratingText, rubro, suggestedMessage, whatsappNumber, whatsappUrl, type Sender } from "./message";

const SENDER_KEY = "lpr.sender";

function loadSender(): Sender {
  try {
    const saved = JSON.parse(localStorage.getItem(SENDER_KEY) ?? "null");
    if (saved && typeof saved.name === "string" && typeof saved.company === "string") return saved;
  } catch { /* sin almacenamiento */ }
  return DEFAULT_SENDER;
}

// Mensaje sugerido para un negocio: se arma con sus datos reales, se puede corregir y se copia o se abre en WhatsApp.
export function MessageDialog({ lead, onClose, onLog }: {
  lead: Lead;
  onClose: () => void;
  onLog?: (note: string) => Promise<void>;   // en Mis prospectos: dejar constancia en las notas
}) {
  const [sender, setSender] = useState<Sender>(loadSender);
  const [text, setText] = useState(() => suggestedMessage(lead, sender));
  const [edited, setEdited] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const number = whatsappNumber(lead);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function changeSender(next: Sender) {
    setSender(next);
    try { localStorage.setItem(SENDER_KEY, JSON.stringify(next)); } catch { /* sin almacenamiento */ }
    if (!edited) setText(suggestedMessage(lead, next)); // si ya lo corregiste a mano, no se pisa
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setStatus("Copiado. Pegalo en WhatsApp, Instagram o donde le escribas.");
    } catch {
      setStatus("No se pudo copiar solo: seleccioná el texto y copialo con Ctrl+C.");
    }
  }

  async function log() {
    if (!onLog) return;
    try {
      await onLog("Le mandé el mensaje de presentación.");
      setStatus("Quedó anotado en el historial del prospecto.");
    } catch (e) {
      setStatus(e instanceof Error ? e.message : String(e));
    }
  }

  const facts = [displayName(lead.name), rubro(lead), ratingText(lead) ?? "sin reseñas", WEB[lead.website_type].label];
  return (
    <>
      <div className="overlay modal-overlay" onClick={onClose} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={`Mensaje sugerido para ${lead.name}`}>
        <div className="modal-header">
          <div className="stack" style={{ gap: 2 }}>
            <h2>Mensaje sugerido</h2>
            <span className="small muted">Armado con: {facts.join(" · ")}</span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} aria-label="Cerrar mensaje">✕</button>
        </div>
        <div className="modal-body">
          <div className="row" style={{ gap: 8 }}>
            <div className="field" style={{ flex: 1 }}>
              <label htmlFor="m-sender">Tu nombre</label>
              <input id="m-sender" className="input" value={sender.name} onChange={(e) => changeSender({ ...sender, name: e.target.value })} />
            </div>
            <div className="field" style={{ flex: 1 }}>
              <label htmlFor="m-company">Empresa</label>
              <input id="m-company" className="input" value={sender.company} onChange={(e) => changeSender({ ...sender, company: e.target.value })} />
            </div>
          </div>
          <div className="field">
            <label htmlFor="m-text">Mensaje</label>
            <textarea id="m-text" className="input textarea" rows={13} value={text}
              onChange={(e) => { setText(e.target.value); setEdited(true); }} />
            {edited && (
              <button type="button" className="btn btn-ghost btn-sm" style={{ alignSelf: "flex-start" }}
                onClick={() => { setText(suggestedMessage(lead, sender)); setEdited(false); }}>
                Volver al texto sugerido
              </button>
            )}
          </div>
          <div className="row wrap" style={{ gap: 8 }}>
            <button className="btn btn-primary btn-sm" onClick={copy}>Copiar</button>
            {number ? (
              <a className="btn btn-secondary btn-sm" href={whatsappUrl(number, text)} target="_blank" rel="noreferrer">Abrir WhatsApp</a>
            ) : (
              <span className="small faint">
                {lead.phone ? `No hay un celular seguro (${lead.phone}): copiá el texto y mandalo por donde corresponda.` : "No tiene teléfono cargado: copiá el texto para Instagram o el mail."}
              </span>
            )}
            {onLog && <button className="btn btn-ghost btn-sm" onClick={log}>Anotar que se lo mandé</button>}
          </div>
          {status && <span className="small muted" role="status">{status}</span>}
        </div>
      </div>
    </>
  );
}
