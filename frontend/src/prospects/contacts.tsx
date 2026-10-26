import { useEffect, useState } from "react";

import { api, type Contact, type ContactKind, type Lead, type ParsedContact } from "../api";
import { plural } from "../format";

// Otros contactos del prospecto (además del teléfono de Maps): mails, teléfonos, WhatsApp y redes. Se cargan a mano,
// pegando el texto de su página (por ejemplo la caja "Detalles" de Facebook) o buscando en su sitio web propio: en los
// dos últimos casos la API propone qué sumar y el usuario elige.

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export const CONTACT_KINDS: Record<ContactKind, { label: string; icon: string; placeholder: string }> = {
  email: { label: "Mail", icon: "✉", placeholder: "nombre@negocio.com" },
  whatsapp: { label: "WhatsApp", icon: "🟢", placeholder: "+54 9 351 555-1234" },
  phone: { label: "Teléfono", icon: "☎", placeholder: "0351 555-1234" },
  instagram: { label: "Instagram", icon: "◎", placeholder: "@usuario" },
  facebook: { label: "Facebook", icon: "f", placeholder: "facebook.com/negocio" },
  web: { label: "Web", icon: "🌐", placeholder: "negocio.com.ar" },
  other: { label: "Otro", icon: "•", placeholder: "lo que sea" },
};
const KIND_ORDER = Object.keys(CONTACT_KINDS) as ContactKind[];

/** Número para wa.me (internacional, sin "+"): quien lo cargó como WhatsApp ya dijo que es un celular. */
export function whatsappDigits(value: string): string | null {
  let d = value.replace(/\D/g, "");
  if (d.startsWith("549")) return d.length >= 12 ? d : null;
  if (d.startsWith("54")) d = d.slice(2);
  if (d.startsWith("0")) d = d.slice(1);
  if (d.length === 12) { // área + 15 + número: se saca el 15
    const at = [2, 3, 4].filter((i) => d.slice(i, i + 2) === "15");
    if (at.length === 1) d = d.slice(0, at[0]) + d.slice(at[0] + 2);
  }
  return d.length === 10 ? `549${d}` : null;
}

const SOCIAL = /(^|\.)(facebook\.com|fb\.com|instagram\.com|wa\.me|whatsapp\.com|linktr\.ee|tiktok\.com)$/i;

/** Su sitio propio, si tiene: la web de Maps (si no es una red social) o la primera web cargada a mano. */
export function siteOf(lead: Lead): string | null {
  const web = lead.raw_website;
  if (web && (lead.website_type === "custom_domain" || lead.website_type === "aggregator")) {
    try {
      if (!SOCIAL.test(new URL(web).hostname)) return web;
    } catch { /* link raro: se prueba con los cargados a mano */ }
  }
  return lead.contacts?.find((c) => c.kind === "web")?.value ?? null;
}

export function siteName(url: string): string {
  try {
    return new URL(/^https?:\/\//i.test(url) ? url : `https://${url}`).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function link(url: string): string {
  return /^https?:\/\//i.test(url) ? url : `https://${url}`;
}

/** Los botones de cada contacto: llamar, escribir por WhatsApp, mandar mail, abrir. */
export function contactActions(c: Contact): { label: string; href: string }[] {
  const tel = `tel:${c.value.replace(/[^\d+]/g, "")}`;
  switch (c.kind) {
    case "email": return [{ label: "Escribir", href: `mailto:${c.value}` }];
    case "phone": return [{ label: "Llamar", href: tel }];
    case "whatsapp": {
      const wa = whatsappDigits(c.value);
      return [{ label: "Llamar", href: tel }, ...(wa ? [{ label: "WhatsApp", href: `https://wa.me/${wa}` }] : [])];
    }
    case "instagram": return [{ label: "Abrir", href: `https://instagram.com/${c.value.replace(/^@/, "")}` }];
    case "facebook":
    case "web": return [{ label: "Abrir", href: link(c.value) }];
    default: return [];
  }
}

/** Lo que se encontró (en un texto pegado o en su web), para elegir qué sumar. Lo que ya estaba no se puede elegir. */
function ChooseContacts({ lead, found, source, empty, onDone, onBack, onCancel }: {
  lead: Lead;
  found: ParsedContact[];
  source: "pegado" | "web";
  empty: string;                                     // qué decir si no hay nada
  onDone: (added: number) => void;
  onBack?: () => void;
  onCancel: () => void;
}) {
  const [chosen, setChosen] = useState<Set<number>>(() => new Set(found.map((c, i) => (c.exists ? -1 : i)).filter((i) => i >= 0)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const items = found.filter((_, i) => chosen.has(i)).map(({ kind, value, label }) => ({ kind, value, label }));
      const result = await api.importContacts(lead.id, items, source);
      onDone(result.added);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  if (found.length === 0) {
    return (
      <>
        <span className="small">{empty}</span>
        <span className="row" style={{ gap: 6 }}>
          {onBack && <button type="button" className="btn btn-secondary btn-sm" onClick={onBack}>Probar con otro texto</button>}
          <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cerrar</button>
        </span>
      </>
    );
  }
  return (
    <>
      <span className="small">Encontré {plural(found.length, "dato", "datos")}. Elegí cuáles sumar:</span>
      <ul className="contact-found">
        {found.map((c, i) => (
          <li key={`${c.kind}-${c.value}`}>
            <label className="check small">
              <input type="checkbox" checked={chosen.has(i)} disabled={c.exists || busy}
                onChange={(e) => setChosen((prev) => {
                  const next = new Set(prev);
                  if (e.target.checked) next.add(i); else next.delete(i);
                  return next;
                })} />
              <span className="contact-kind">{CONTACT_KINDS[c.kind].label}</span>
              <span>{c.value}</span>
              {c.exists && <span className="faint">(ya está)</span>}
            </label>
          </li>
        ))}
      </ul>
      <span className="row" style={{ gap: 6 }}>
        <button type="button" className="btn btn-primary btn-sm" disabled={chosen.size === 0 || busy} onClick={save}>
          {busy ? "Guardando…" : `Sumar ${chosen.size}`}
        </button>
        {onBack && <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onBack}>Volver</button>}
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancelar</button>
      </span>
      {error && <span className="field-error" role="alert">{error}</span>}
    </>
  );
}

function WebPanel({ lead, site, onDone, onCancel }: { lead: Lead; site: string; onDone: (added: number) => void; onCancel: () => void }) {
  const [result, setResult] = useState<{ url: string; pages: number; contacts: ParsedContact[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api.contactsFromWeb(lead.id)
      .then((r) => alive && setResult(r))
      .catch((e) => alive && setError(errorText(e)));
    return () => { alive = false; };
  }, [lead.id]);

  return (
    <div className="contact-paste" role="group" aria-label="Buscar en su web">
      {error ? (
        <>
          <span className="field-error" role="alert">{error}</span>
          <span className="row"><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cerrar</button></span>
        </>
      ) : result == null ? (
        <span className="small muted" role="status">Buscando en {siteName(site)}… (inicio y páginas de contacto)</span>
      ) : (
        <>
          <span className="hint">Leí {plural(result.pages, "página", "páginas")} de {siteName(result.url)}.</span>
          <ChooseContacts lead={lead} found={result.contacts} source="web" onDone={onDone} onCancel={onCancel}
            empty="No encontré mails ni otros datos de contacto publicados en su web. Probá mirando su página a mano o pegando sus datos." />
        </>
      )}
    </div>
  );
}

function PastePanel({ lead, onDone, onCancel }: { lead: Lead; onDone: (added: number) => void; onCancel: () => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<ParsedContact[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function read() {
    setBusy(true);
    setError(null);
    try {
      setFound(await api.parseContacts(lead.id, text));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="contact-paste" role="group" aria-label="Pegar datos de su página">
      {found == null ? (
        <>
          <span className="hint">
            Abrí su página (Facebook, Instagram, un directorio), copiá la parte con sus datos y pegala acá. Solo se lee
            el texto que pegás.
          </span>
          <textarea className="input textarea" rows={5} value={text} disabled={busy} aria-label="Texto pegado"
            placeholder={"Blvd. Mitre 517, Córdoba\n0351 202-8082\n+54 9 351 202-8082\nnegocio@gmail.com"}
            onChange={(e) => setText(e.target.value)} />
          <span className="row" style={{ gap: 6 }}>
            <button type="button" className="btn btn-primary btn-sm" disabled={!text.trim() || busy} onClick={read}>
              {busy ? "Leyendo…" : "Leer datos"}
            </button>
            <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancelar</button>
          </span>
        </>
      ) : (
        <ChooseContacts lead={lead} found={found} source="pegado" onDone={onDone} onBack={() => setFound(null)} onCancel={onCancel}
          empty="No encontré mails, teléfonos ni redes en ese texto." />
      )}
      {error && <span className="field-error" role="alert">{error}</span>}
    </div>
  );
}

function AddForm({ lead, onDone, onCancel }: { lead: Lead; onDone: () => void; onCancel: () => void }) {
  const [kind, setKind] = useState<ContactKind>("email");
  const [value, setValue] = useState("");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    if (!value.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.addContact(lead.id, { kind, value: value.trim(), label: label.trim() || null });
      onDone();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <div className="contact-add" role="group" aria-label="Agregar contacto">
      <span className="row" style={{ gap: 6 }}>
        <select className="select select-sm" value={kind} disabled={busy} aria-label="Tipo de contacto"
          onChange={(e) => setKind(e.target.value as ContactKind)}>
          {KIND_ORDER.map((k) => <option key={k} value={k}>{CONTACT_KINDS[k].label}</option>)}
        </select>
        <input className="input input-sm" style={{ flex: 1 }} value={value} maxLength={200} disabled={busy} aria-label="Dato"
          placeholder={CONTACT_KINDS[kind].placeholder} onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()} />
      </span>
      <span className="row" style={{ gap: 6 }}>
        <input className="input input-sm" style={{ flex: 1 }} value={label} maxLength={40} disabled={busy} aria-label="De quién es"
          placeholder="De quién es (opcional): el dueño, administración…" onChange={(e) => setLabel(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()} />
        <button type="button" className="btn btn-primary btn-sm" disabled={!value.trim() || busy} onClick={save}>
          {busy ? "Guardando…" : "Agregar"}
        </button>
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancelar</button>
      </span>
      {error && <span className="field-error" role="alert">{error}</span>}
    </div>
  );
}

export function ContactsSection({ lead, onSaved }: { lead: Lead; onSaved: (lead: Lead) => void }) {
  const [mode, setMode] = useState<"add" | "paste" | "web" | null>(null);
  const [note, setNote] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const contacts = lead.contacts ?? [];
  const site = siteOf(lead);

  async function refresh(text?: string) {
    setMode(null);
    try {
      onSaved(await api.prospect(lead.id));
      setNote(text ? { kind: "info", text } : null);
    } catch (e) {
      setNote({ kind: "error", text: errorText(e) });
    }
  }

  async function remove(c: Contact) {
    if (!window.confirm(`¿Quitar ${c.value}?`)) return;
    try {
      await api.deleteContact(lead.id, c.id);
      await refresh();
    } catch (e) {
      setNote({ kind: "error", text: errorText(e) });
    }
  }

  return (
    <div className="field">
      <span className="label">Otros contactos{contacts.length ? ` · ${contacts.length}` : ""}</span>
      {contacts.length > 0 ? (
        <ul className="contact-list">
          {contacts.map((c) => (
            <li key={c.id} aria-label={`${CONTACT_KINDS[c.kind].label} ${c.value}`}>
              <span className="contact-kind" title={CONTACT_KINDS[c.kind].label}>{CONTACT_KINDS[c.kind].icon}</span>
              <span className="contact-value">
                <span>{c.value}</span>
                {c.label && <span className="small faint"> · {c.label}</span>}
              </span>
              {contactActions(c).map((a) => (
                <a key={a.label} className="btn btn-ghost btn-xs" href={a.href} target={a.href.startsWith("http") ? "_blank" : undefined}
                  rel="noreferrer">{a.label}</a>
              ))}
              <button type="button" className="btn btn-ghost btn-xs contact-x" onClick={() => remove(c)}
                aria-label={`Quitar ${c.value}`} title="Quitar">✕</button>
            </li>
          ))}
        </ul>
      ) : mode == null && <span className="small faint">Solo el teléfono de Maps. Sumá mails, WhatsApp o redes.</span>}
      {mode === "add" && <AddForm lead={lead} onDone={() => refresh("Contacto agregado.")} onCancel={() => setMode(null)} />}
      {mode === "web" && site && (
        <WebPanel lead={lead} site={site} onCancel={() => setMode(null)}
          onDone={(added) => refresh(added ? `Se ${added === 1 ? "sumó 1 contacto" : `sumaron ${added} contactos`} de su web.` : "No había nada nuevo para sumar.")} />
      )}
      {mode === "paste" && (
        <PastePanel lead={lead} onCancel={() => setMode(null)}
          onDone={(added) => refresh(added ? `Se ${added === 1 ? "sumó 1 contacto" : `sumaron ${added} contactos`}.` : "No había nada nuevo para sumar.")} />
      )}
      {mode == null && (
        <span className="row" style={{ gap: 6 }}>
          <button type="button" className="btn btn-secondary btn-sm" disabled={!site}
            title={site ? `Lee ${siteName(site)}: inicio y páginas de contacto` : "No tiene sitio web propio"}
            onClick={() => { setNote(null); setMode("web"); }}>Buscar mail en su web</button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setNote(null); setMode("paste"); }}>Pegar datos de su página</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setNote(null); setMode("add"); }}>＋ Agregar a mano</button>
        </span>
      )}
      {mode == null && !site && (
        <span className="hint">
          No tiene sitio web propio{lead.website_type === "social_media" ? " (solo redes)" : ""}: abrí su página, copiá sus datos y usá
          «Pegar datos de su página». Si sabés su web, agregala a mano como «Web» y se habilita la búsqueda.
        </span>
      )}
      {note && <span className={note.kind === "error" ? "field-error" : "hint"} role={note.kind === "error" ? "alert" : "status"}>{note.text}</span>}
    </div>
  );
}
