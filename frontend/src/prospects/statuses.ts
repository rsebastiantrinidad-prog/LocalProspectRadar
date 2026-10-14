import type { ProspectStatus } from "../api";

// Columnas del tablero, en orden. El color identifica la columna en el tablero y en el historial.
export const STATUSES: { key: ProspectStatus; label: string; color: string; help: string }[] = [
  { key: "pendiente", label: "Pendiente", color: "#93a1b8", help: "Guardado, todavía sin contactar" },
  { key: "contactado", label: "Contactado", color: "#6b9cff", help: "Ya hubo un primer contacto" },
  { key: "propuesta", label: "Propuesta enviada", color: "#f5c04a", help: "Tiene una propuesta o presupuesto" },
  { key: "cerrado", label: "Cerrado", color: "#22c7be", help: "Aceptó: es cliente" },
  { key: "rechazado", label: "Rechazado", color: "#f26b6b", help: "No le interesó" },
  { key: "freezado", label: "Freezado", color: "#9ad7ff", help: "En pausa: retomar más adelante" },
];

export const STATUS_BY_KEY = Object.fromEntries(STATUSES.map((s) => [s.key, s])) as Record<ProspectStatus, (typeof STATUSES)[number]>;

export function daysSince(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const days = Math.floor((now - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "hoy";
  if (days === 1) return "ayer";
  return `hace ${days} días`;
}
