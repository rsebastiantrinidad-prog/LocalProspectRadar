// Formatos para Argentina (coma decimal, fechas en castellano).

const LOCALE = "es-AR";

export function pct(value: number | null | undefined, digits = 0): string {
  if (value == null || Number.isNaN(value)) return "—";
  return `${(value * 100).toLocaleString(LOCALE, { maximumFractionDigits: digits, minimumFractionDigits: 0 })}%`;
}

export function num(value: number | null | undefined): string {
  return value == null ? "—" : value.toLocaleString(LOCALE);
}

export function usd(value: number | null | undefined): string {
  if (value == null) return "—";
  if (value === 0) return "USD 0";
  if (value < 0.01) return "menos de USD 0,01";
  return `USD ${value.toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function minutes(value: number | null | undefined): string {
  if (value == null) return "—";
  if (value < 1) return "menos de 1 min";
  const total = Math.round(value);
  if (total < 60) return `~${total} min`;
  const h = Math.floor(total / 60);
  const m = total % 60;
  return m ? `~${h} h ${m} min` : `~${h} h`;
}

export function seconds(value: number | null | undefined): string {
  if (value == null) return "—";
  if (value < 60) return `${Math.max(1, Math.round(value))} s`;
  if (value >= 86_400) { // esperas de cupo diario: días y horas
    const hours = Math.round(value / 3600);
    const d = Math.floor(hours / 24), h = hours % 24;
    return `${d} ${d === 1 ? "día" : "días"}${h ? ` ${h} h` : ""}`;
  }
  if (value >= 3600) {
    const mins = Math.round(value / 60);
    const h = Math.floor(mins / 60), m = mins % 60;
    return m ? `${h} h ${m} min` : `${h} h`;
  }
  const total = Math.round(value); // redondear antes de partir: 3599,9 s no puede dar "59 min 60 s"
  const m = Math.floor(total / 60);
  const s = total % 60;
  return s ? `${m} min ${s} s` : `${m} min`;
}

function toDate(iso: string): Date {
  // "2026-06-01" es una fecha sin hora: se interpreta local para que no cambie de día
  return /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(`${iso}T12:00:00`) : new Date(iso);
}

export function date(iso: string | null | undefined): string {
  if (!iso) return "—";
  return toDate(iso).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });
}

export function monthYear(iso: string | null | undefined): string {
  if (!iso) return "—";
  return toDate(iso).toLocaleDateString(LOCALE, { month: "short", year: "numeric" }).replace(" de ", " ");
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return toDate(iso).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

/** Hora del día, "18:25". */
export function clock(iso: string | null | undefined): string {
  if (!iso) return "—";
  return toDate(iso).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

export function plural(n: number, one: string, many: string): string {
  return `${num(n)} ${n === 1 ? one : many}`;
}

export function capitalize(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}
