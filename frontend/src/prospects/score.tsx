import type { InstagramState, Lead, ProspectScore, Quadrant, ScoreReason } from "../api";

// Los cuatro tipos de prospecto según necesidad digital (eje 1) y propensión a comprar (eje 2).
export const QUADRANTS: Record<Quadrant, { label: string; chip: string; help: string }> = {
  ideal: { label: "Cliente ideal", chip: "teal", help: "Necesita una solución digital y tiene señales de que la compraría." },
  educar: { label: "Hay que educarlo", chip: "yellow", help: "Necesita, pero muestra poca predisposición: ciclo de venta más largo." },
  mejora: { label: "Venta de mejora", chip: "blue", help: "Ya es digital: ofrecé mejorar lo que tiene (automatizar, turnos, una web mejor)." },
  descartar: { label: "Descartar", chip: "", help: "Poca necesidad y poca predisposición, por lo que se sabe hoy." },
};

export const QUADRANT_ORDER: Quadrant[] = ["ideal", "educar", "mejora", "descartar"];

export const INSTAGRAM: { key: InstagramState | ""; label: string }[] = [
  { key: "", label: "Sin revisar" },
  { key: "activo", label: "Activo (publica seguido)" },
  { key: "poco_activo", label: "Poco activo" },
  { key: "no_tiene", label: "No tiene" },
];

export function confidenceText(c: number): string {
  return c >= 0.8 ? "confianza alta" : c >= 0.55 ? "confianza media" : "confianza baja";
}

export function scoreTitle(s: ProspectScore | null | undefined): string {
  if (!s || s.priority == null) return "Sin puntaje";
  return `Necesidad ${s.need} (${confidenceText(s.need_confidence)}) · Propensión ${s.propensity} (${confidenceText(s.propensity_confidence)})`;
}

export function QuadrantChip({ score, withPriority = false }: { score: ProspectScore | null | undefined; withPriority?: boolean }) {
  if (!score?.quadrant) return null;
  const q = QUADRANTS[score.quadrant];
  return (
    <span className={`chip ${q.chip}`} title={`${q.help}\n${scoreTitle(score)}`}>
      {withPriority && score.priority != null ? `${score.priority} · ` : ""}{q.label}
    </span>
  );
}

const EFFECT: Record<ScoreReason["effect"], { cls: string; sign: string; label: string }> = {
  "+": { cls: "plus", sign: "+", label: "suma" },
  "-": { cls: "minus", sign: "−", label: "resta" },
  "?": { cls: "unknown", sign: "?", label: "sin dato" },
};

function Reasons({ title, value, confidence, reasons }: { title: string; value: number | null; confidence: number; reasons: ScoreReason[] }) {
  return (
    <div className="score-col">
      <div className="score-col-head">
        <span className="label">{title}</span>
        <strong className="num">{value ?? "—"}</strong>
        <span className="small faint">{confidenceText(confidence)}</span>
      </div>
      <ul className="reasons">
        {reasons.map((r) => (
          <li key={r.text} className={EFFECT[r.effect].cls}>
            <span className={`fx ${EFFECT[r.effect].cls}`} aria-label={EFFECT[r.effect].label}>{EFFECT[r.effect].sign}</span>
            <span>{r.text}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function instagramLink(lead: Lead): string {
  if (lead.raw_website && /instagram\.com/i.test(lead.raw_website)) return lead.raw_website;
  return `https://www.google.com/search?q=${encodeURIComponent(`${lead.name} instagram`)}`;
}

// "Por qué" de un prospecto: prioridad, sus dos puntajes con las señales que los explican y la casilla de Instagram.
export function ScoreSection({ lead, onInstagram, saving }: {
  lead: Lead;
  onInstagram: (value: InstagramState | "") => void;
  saving?: boolean;
}) {
  const s = lead.prospect_score;
  if (!s) return null;
  const q = s.quadrant ? QUADRANTS[s.quadrant] : null;
  const ownInstagram = !!lead.raw_website && /instagram\.com/i.test(lead.raw_website);
  return (
    <section className="score-box" aria-label="Por qué este prospecto">
      <div className="score-head">
        <span className="score-big num" title="Prioridad: media geométrica de necesidad y propensión">{s.priority ?? "—"}</span>
        <div className="stack" style={{ gap: 3 }}>
          {q && <span className={`chip ${q.chip}`} style={{ alignSelf: "flex-start" }}>{q.label}</span>}
          {q && <span className="small muted">{q.help}</span>}
        </div>
      </div>
      <div className="score-cols">
        <Reasons title="Necesidad digital" value={s.need} confidence={s.need_confidence} reasons={s.need_reasons} />
        <Reasons title="Propensión a comprar" value={s.propensity} confidence={s.propensity_confidence} reasons={s.propensity_reasons} />
      </div>
      <div className="field" style={{ marginTop: 4 }}>
        <label htmlFor="p-instagram">Su Instagram</label>
        <div className="row" style={{ gap: 8 }}>
          <select id="p-instagram" className="select" value={lead.instagram ?? ""} disabled={saving}
            onChange={(e) => onInstagram(e.target.value as InstagramState | "")}>
            {INSTAGRAM.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
          </select>
          <a className="btn btn-ghost btn-sm" href={instagramLink(lead)} target="_blank" rel="noreferrer">
            {ownInstagram ? "Abrir su Instagram" : "Buscarlo"}
          </a>
        </div>
        <span className="hint">Mirá cuándo publicó por última vez: un Instagram activo es la mejor señal de que invierte en lo digital.</span>
      </div>
    </section>
  );
}
