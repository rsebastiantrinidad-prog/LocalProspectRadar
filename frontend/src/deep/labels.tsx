import type { RunStatus, Scope } from "../api";

export const SCOPES: Record<Scope, { label: string; color: string; help: string }> = {
  sector: { label: "Del sector", color: "teal", help: "Lo sufre una buena parte de los negocios analizados (30% o más)." },
  varios: { label: "Varios negocios", color: "blue", help: "Aparece en más de un negocio, pero no en una buena parte." },
  concentrado: { label: "Concentrado", color: "orange", help: "La mayoría de las quejas vienen de un solo negocio." },
  "un negocio": { label: "Un negocio", color: "", help: "Solo aparece en un negocio: es un problema de ese negocio, no del rubro." },
};

export const SCOPE_ORDER: Scope[] = ["sector", "varios", "concentrado", "un negocio"];

const STATUS: Record<RunStatus, { label: string; color: string }> = {
  running: { label: "En curso", color: "teal" },
  done: { label: "Completo", color: "blue" },
  stopped: { label: "Detenido", color: "yellow" },
  error: { label: "Error", color: "red" },
};

export function StatusChip({ status }: { status: RunStatus }) {
  const s = STATUS[status];
  return <span className={`chip ${s.color}`}>{s.label}</span>;
}

export function ScopeChip({ scope }: { scope: Scope }) {
  const s = SCOPES[scope];
  return <span className={`chip ${s.color}`} title={s.help}>{s.label}</span>;
}

export function gravityLabel(avg: number): string {
  if (avg >= 2.5) return "muy grave";
  if (avg >= 1.75) return "seria";
  return "molestia";
}

export function Gravity({ value }: { value: number }) {
  const on = Math.round(value);
  return (
    <span className="gravity" aria-label={`Gravedad ${value.toLocaleString("es-AR")} de 3`}>
      {[1, 2, 3].map((n) => <i key={n} className={n <= on ? "on" : ""} />)}
    </span>
  );
}

export function Stars({ n }: { n: number | null }) {
  if (n == null) return null;
  return (
    <span className="stars" aria-label={n === 1 ? "1 estrella" : `${n} estrellas`}>
      {"★".repeat(n)}<span className="stars-off">{"★".repeat(Math.max(0, 5 - n))}</span>
    </span>
  );
}
