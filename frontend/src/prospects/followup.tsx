import { useState, type KeyboardEvent } from "react";

import type { FollowUp, Lead, Priority } from "../api";
import { plural } from "../format";

// Prioridad asignada a mano (distinta del puntaje automático: esta la decidís vos).
export const PRIORITIES: Record<Priority, { label: string; chip: string; sign: string; rank: number }> = {
  alta: { label: "Alta", chip: "red", sign: "▲", rank: 0 },
  media: { label: "Media", chip: "yellow", sign: "●", rank: 1 },
  baja: { label: "Baja", chip: "", sign: "▼", rank: 2 },
};
export const PRIORITY_ORDER: Priority[] = ["alta", "media", "baja"];

export function priorityRank(p: Priority | null | undefined): number {
  return p ? PRIORITIES[p].rank : 3;
}

export function PriorityChip({ priority }: { priority: Priority | null | undefined }) {
  if (!priority) return null;
  const p = PRIORITIES[priority];
  return <span className={`chip ${p.chip}`} title={`Prioridad ${p.label.toLowerCase()}`}>{p.sign} {p.label}</span>;
}

// --------------------------------------------------------------------------- fechas (días locales)

export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function addDays(days: number, from = new Date()): string {
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate() + days);
  return isoDay(d);
}

/** "hoy", "mañana", "ayer" o "jue 23 oct". */
export function dayText(day: string, today = new Date()): string {
  const [y, m, d] = day.split("-").map(Number);
  const target = new Date(y, m - 1, d);
  const diff = Math.round((target.getTime() - new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()) / 86_400_000);
  if (diff === 0) return "hoy";
  if (diff === 1) return "mañana";
  if (diff === -1) return "ayer";
  return target.toLocaleDateString("es-AR", { weekday: "short", day: "numeric", month: "short" }).replace(",", "").replace(".", "");
}

// --------------------------------------------------------------------------- avisos de seguimiento

export function followUpText(f: FollowUp): string {
  if (f.kind === "due") {
    const late = f.days_late ?? 0;
    return late === 0 ? "Volver a contactar hoy" : `Volver a contactar: venció hace ${plural(late, "día", "días")}`;
  }
  const hours = f.hours ?? 48;
  return `Sin novedades hace ${plural(Math.floor(hours / 24), "día", "días")}`;
}

export function FollowUpBadge({ followUp }: { followUp: FollowUp | null | undefined }) {
  if (!followUp) return null;
  return (
    <span className={`chip ${followUp.kind === "due" ? "orange" : "yellow"} follow-chip`} role="status"
      title={followUp.kind === "due" ? "Llegó la fecha que agendaste" : "Pasaron más de 48 h desde la última nota o cambio de columna"}>
      {followUpText(followUp)}
    </span>
  );
}

// Cuando cambia algo que mueve los avisos (nota, columna, fecha), el menú vuelve a contar sin esperar.
export const FOLLOW_UPS_CHANGED = "lpr:follow-ups-changed";
export function notifyFollowUps(): void {
  window.dispatchEvent(new Event(FOLLOW_UPS_CHANGED));
}

// --------------------------------------------------------------------------- tags

export function TagsInput({ value, suggestions, onChange, disabled }: {
  value: string[];
  suggestions: string[];
  onChange: (tags: string[]) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const tag = raw.replace(/,/g, " ").split(/\s+/).join(" ").trim().slice(0, 30);
    setText("");
    if (!tag || value.some((t) => t.toLowerCase() === tag.toLowerCase()) || value.length >= 8) return;
    // si ya existe con otra mayúscula en otro prospecto, se usa esa escritura (para que el filtro los junte)
    onChange([...value, suggestions.find((s) => s.toLowerCase() === tag.toLowerCase()) ?? tag]);
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(text); }
    else if (e.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
  };
  const free = suggestions.filter((s) => !value.some((t) => t.toLowerCase() === s.toLowerCase()));
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="chips-input">
        {value.map((t) => (
          <span key={t} className="chip blue">
            {t}
            <button type="button" className="chip-x" aria-label={`Quitar tag ${t}`} disabled={disabled}
              onClick={() => onChange(value.filter((x) => x !== t))}>×</button>
          </span>
        ))}
        <input id="p-tags" value={text} disabled={disabled || value.length >= 8} aria-label="Agregar tag"
          placeholder={value.length ? "" : "Ej.: web, turnos, volver en marzo…"} list="p-tags-list"
          onChange={(e) => setText(e.target.value)} onKeyDown={onKey} onBlur={() => text.trim() && add(text)} />
        <datalist id="p-tags-list">{free.map((s) => <option key={s} value={s} />)}</datalist>
      </div>
      {free.length > 0 && (
        <div className="row wrap" style={{ gap: 4 }}>
          {free.slice(0, 8).map((s) => (
            <button key={s} type="button" className="chip" disabled={disabled} onClick={() => add(s)}>+ {s}</button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Todos los tags usados en el tablero, de los más usados a los menos. */
export function allTags(leads: Lead[]): string[] {
  const count = new Map<string, number>();
  for (const l of leads) for (const t of l.tags ?? []) count.set(t, (count.get(t) ?? 0) + 1);
  return [...count.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "es")).map(([t]) => t);
}
