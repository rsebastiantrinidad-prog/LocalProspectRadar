import { useEffect, useMemo, useState } from "react";

import type { Lead, ListTemplate } from "../api";
import { WEB } from "../search/web";
import { whatsappDigits } from "./contacts";
import {
  DEFAULT_SENDER, insights, proposalMessage, ratingText, rubro, shortName, suggestedMessage, whatsappNumber, whatsappUrl,
  type Sender,
} from "./message";
import { CHANNELS, fillTemplate } from "./templates";

const SENDER_KEY = "lpr.sender";

function loadSender(): Sender {
  try {
    const saved = JSON.parse(localStorage.getItem(SENDER_KEY) ?? "null");
    if (saved && typeof saved.name === "string" && typeof saved.company === "string") return { ...DEFAULT_SENDER, ...saved };
  } catch { /* sin almacenamiento */ }
  return DEFAULT_SENDER;
}

type Step = "first" | "proposal";

const STEPS: { key: Step; label: string; note: string }[] = [
  { key: "first", label: "1 · Primer mensaje", note: "Le mandé el mensaje de presentación." },
  { key: "proposal", label: "2 · Cuando responde", note: "Le pasé la propuesta." },
];

/** El WhatsApp del prospecto: el que tenga cargado en sus contactos o, si no, su teléfono si es un celular seguro. */
function whatsappOf(lead: Lead): string | null {
  for (const c of lead.contacts ?? []) {
    if (c.kind === "whatsapp") {
      const n = whatsappDigits(c.value);
      if (n) return n;
    }
  }
  return whatsappNumber(lead);
}

// Un mensaje guardado de la lista, con los datos del prospecto ya puestos: se elige, se retoca y se manda.
function ListMessage({ lead, templates, sender, onLog, setStatus }: {
  lead: Lead;
  templates: ListTemplate[];
  sender: Sender;
  onLog?: (note: string) => Promise<void>;
  setStatus: (text: string | null) => void;
}) {
  const [id, setId] = useState(templates[0].id);
  const template = templates.find((t) => t.id === id) ?? templates[0];
  const body = useMemo(() => fillTemplate(template.body, lead, sender), [template, lead, sender]);
  const subject = useMemo(() => (template.subject ? fillTemplate(template.subject, lead, sender) : null), [template, lead, sender]);
  const [text, setText] = useState(body.text);
  const [via, setVia] = useState<string | null>(null);
  useEffect(() => { setText(body.text); setVia(null); }, [body.text]);
  const missing = [...new Set([...body.missing, ...(subject?.missing ?? [])])];
  const unknown = [...new Set([...body.unknown, ...(subject?.unknown ?? [])])];
  const number = template.channel !== "email" ? whatsappOf(lead) : null;
  const email = lead.contacts?.find((c) => c.kind === "email")?.value ?? null;
  const mailto = `mailto:${email ?? ""}?${new URLSearchParams({ subject: subject?.text ?? "", body: text }).toString().replace(/\+/g, "%20")}`;

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setStatus("Copiado.");
    } catch {
      setStatus("No se pudo copiar solo: seleccioná el texto y copialo con Ctrl+C.");
    }
  }

  async function log() {
    if (!onLog) return;
    try {
      await onLog(`Le mandé el mensaje «${template.name}»${via ? ` por ${via}` : ""}.`);
      setStatus("Quedó anotado en el historial del prospecto.");
    } catch (e) {
      setStatus(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <>
      <div className="field">
        <label htmlFor="m-template">Mensaje guardado</label>
        <select id="m-template" className="select" value={template.id} onChange={(e) => { setId(Number(e.target.value)); setStatus(null); }}>
          {templates.map((t) => <option key={t.id} value={t.id}>{t.name} · {CHANNELS[t.channel]}</option>)}
        </select>
      </div>
      {(missing.length > 0 || unknown.length > 0) && (
        <div className="alert warning" role="status">
          {missing.length > 0 && <>Falta un dato de este prospecto: {missing.map((m) => `{${m}}`).join(", ")}. Completalo a mano antes de mandar. </>}
          {unknown.length > 0 && <>No conozco {unknown.map((m) => `{${m}}`).join(", ")}: revisá el mensaje guardado.</>}
        </div>
      )}
      {subject && (
        <div className="field">
          <span className="label">Asunto</span>
          <span className="small">{subject.text}</span>
        </div>
      )}
      <div className="field">
        <label htmlFor="m-list-text">Mensaje</label>
        <textarea id="m-list-text" className="input textarea" rows={10} value={text} onChange={(e) => setText(e.target.value)} />
        <span className="small faint">{text.length} caracteres · los cambios son solo para este envío</span>
      </div>
      <div className="row wrap" style={{ gap: 8 }}>
        <button className="btn btn-primary btn-sm" onClick={copy}>Copiar</button>
        {template.channel !== "email" && (number ? (
          <a className="btn btn-secondary btn-sm" href={whatsappUrl(number, text)} target="_blank" rel="noreferrer"
            onClick={() => setVia("WhatsApp")}>Abrir WhatsApp</a>
        ) : (
          <span className="small faint">Sin WhatsApp seguro: cargalo en «Otros contactos» o copiá el texto.</span>
        ))}
        {template.channel !== "whatsapp" && (
          <a className="btn btn-secondary btn-sm" href={mailto} onClick={() => setVia("mail")}
            title={email ? `Para ${email}` : "No tiene mail cargado: completá el destinatario"}>Abrir mail</a>
        )}
        {template.channel !== "whatsapp" && !email && <span className="small faint">Sin mail cargado: completá el destinatario.</span>}
        {onLog && <button className="btn btn-ghost btn-sm" onClick={log}>Anotar que se lo mandé</button>}
      </div>
    </>
  );
}

// Mensaje sugerido para un negocio, en dos pasos: el primero (corto, sobre lo que destacan sus clientes, para que
// responda) y el de la propuesta. Se puede corregir, copiar, abrir en WhatsApp y, en Mis prospectos, anotar. Si su
// lista tiene mensajes guardados, también se pueden usar esos ("De la lista").
export function MessageDialog({ lead, onClose, onLog, templates = [] }: {
  lead: Lead;
  onClose: () => void;
  onLog?: (note: string) => Promise<void>;   // en Mis prospectos: dejar constancia en las notas
  templates?: ListTemplate[];                // los mensajes guardados de su lista
}) {
  const [mode, setMode] = useState<"suggested" | "list">(templates.length ? "list" : "suggested");
  const info = useMemo(() => insights(lead), [lead]);
  const [sender, setSender] = useState<Sender>(loadSender);
  const [step, setStep] = useState<Step>("first");
  const [quote, setQuote] = useState<string | null>(info.quotes[0] ?? null);
  const generate = (s: Step, who: Sender, q: string | null) => (s === "first" ? suggestedMessage(lead, who, q) : proposalMessage(lead, who));
  const [text, setText] = useState(() => generate("first", sender, quote));
  const [edited, setEdited] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const number = whatsappNumber(lead);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // vuelve a armar el texto; si lo corregiste a mano solo lo pisa cuando lo pedís (o al cambiar de paso o de cita)
  function regenerate(next: { step?: Step; sender?: Sender; quote?: string | null }, force = false) {
    const s = next.step ?? step, who = next.sender ?? sender, q = next.quote !== undefined ? next.quote : quote;
    if (force || !edited) {
      setText(generate(s, who, q));
      setEdited(false);
    }
  }

  function changeSender(next: Sender) {
    setSender(next);
    try { localStorage.setItem(SENDER_KEY, JSON.stringify(next)); } catch { /* sin almacenamiento */ }
    regenerate({ sender: next });
  }

  function changeStep(next: Step) {
    setStep(next);
    setStatus(null);
    regenerate({ step: next }, true);
  }

  function changeQuote(next: string | null) {
    setQuote(next);
    regenerate({ quote: next }, true);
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
      await onLog(STEPS.find((s) => s.key === step)!.note);
      setStatus("Quedó anotado en el historial del prospecto.");
    } catch (e) {
      setStatus(e instanceof Error ? e.message : String(e));
    }
  }

  const facts = [shortName(lead.name), rubro(lead), ratingText(lead) ?? "sin reseñas", WEB[lead.website_type].label];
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
          {templates.length > 0 && (
            <div className="segmented" role="tablist" aria-label="Tipo de mensaje">
              <button type="button" role="tab" aria-selected={mode === "list"} className={mode === "list" ? "on" : ""}
                onClick={() => { setMode("list"); setStatus(null); }}>De la lista · {templates.length}</button>
              <button type="button" role="tab" aria-selected={mode === "suggested"} className={mode === "suggested" ? "on" : ""}
                onClick={() => { setMode("suggested"); setStatus(null); }}>Sugerido</button>
            </div>
          )}
          {mode === "list" && templates.length > 0 ? (
            <ListMessage lead={lead} templates={templates} sender={sender} onLog={onLog} setStatus={setStatus} />
          ) : (<>
          <div className="segmented" role="tablist" aria-label="Paso">
            {STEPS.map((s) => (
              <button key={s.key} type="button" role="tab" aria-selected={step === s.key} className={step === s.key ? "on" : ""}
                onClick={() => changeStep(s.key)}>{s.label}</button>
            ))}
          </div>

          {step === "first" ? (
            <section className="praise-box" aria-label="Lo que destacan sus clientes">
              <span className="label">Lo que destacan sus clientes</span>
              {info.praises.length ? (
                <div className="row wrap" style={{ gap: 6 }}>
                  {info.praises.map((p) => (
                    <span key={p.key} className="chip teal" title={[
                      p.reviews ? `${p.reviews} de las reseñas positivas que se ven` : "",
                      p.mentions ? `${p.mentions} menciones en los temas de Maps` : "",
                    ].filter(Boolean).join(" · ")}>{p.label}</span>
                  ))}
                </div>
              ) : (
                <span className="small faint">Sus reseñas visibles no dicen nada concreto: el mensaje usa su rating.</span>
              )}
              {info.quotes.length > 0 && (
                <div className="stack" style={{ gap: 4 }} role="radiogroup" aria-label="Cita de un cliente">
                  {info.quotes.map((q) => (
                    <label key={q} className="check small quote-option">
                      <input type="radio" name="m-quote" checked={quote === q} onChange={() => changeQuote(q)} />
                      <span>«{q}»</span>
                    </label>
                  ))}
                  <label className="check small quote-option">
                    <input type="radio" name="m-quote" checked={quote === null} onChange={() => changeQuote(null)} />
                    <span className="muted">Sin cita</span>
                  </label>
                </div>
              )}
            </section>
          ) : (
            <div className="field">
              <label htmlFor="m-proposal">Link de la propuesta</label>
              <input id="m-proposal" className="input" value={sender.proposalUrl}
                onChange={(e) => changeSender({ ...sender, proposalUrl: e.target.value })} />
              <span className="hint">Se recuerda para la próxima. Si este negocio es de otro rubro, cambialo por su propuesta.</span>
            </div>
          )}

          <div className="field">
            <label htmlFor="m-text">Mensaje</label>
            <textarea id="m-text" className="input textarea" rows={step === "first" ? 11 : 6} value={text}
              onChange={(e) => { setText(e.target.value); setEdited(true); }} />
            <div className="row" style={{ gap: 8 }}>
              <span className="small faint">{text.length} caracteres{step === "first" ? " · corto, para que lo lea de una pasada" : ""}</span>
              <span className="spacer" />
              {edited && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => regenerate({}, true)}>Volver al texto sugerido</button>
              )}
            </div>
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
          </>)}

          <details className="small muted">
            <summary>Tu firma</summary>
            <div className="row" style={{ gap: 8, marginTop: 8 }}>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor="m-sender">Tu nombre</label>
                <input id="m-sender" className="input" value={sender.name} onChange={(e) => changeSender({ ...sender, name: e.target.value })} />
              </div>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor="m-company">Empresa</label>
                <input id="m-company" className="input" value={sender.company} onChange={(e) => changeSender({ ...sender, company: e.target.value })} />
              </div>
            </div>
          </details>

          {status && <span className="small muted" role="status">{status}</span>}
        </div>
      </div>
    </>
  );
}
