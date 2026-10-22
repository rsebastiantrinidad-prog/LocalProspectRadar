import type { ProspectList, ProspectStatus, BoardStage } from "../api";

function stage(key: string, label: string, color: string, help: string, position: number, open: boolean): BoardStage {
  return { id: null, key, label, color, help, position, open, entry: position === 0, count: 0 };
}

// Las columnas con las que arranca cada lista (las mismas que guarda la API). Se usan si una lista todavía no trae
// las suyas y para nombrar estados viejos del historial. El color identifica la columna en el tablero y el historial.
export const STATUSES: BoardStage[] = [
  stage("pendiente", "Pendiente", "#93a1b8", "Guardado, todavía sin contactar", 0, true),
  stage("contactado", "Contactado", "#6b9cff", "Ya hubo un primer contacto", 1, true),
  stage("propuesta", "Propuesta enviada", "#f5c04a", "Tiene una propuesta o presupuesto", 2, true),
  stage("cerrado", "Cerrado", "#22c7be", "Aceptó: es cliente", 3, false),
  stage("rechazado", "Rechazado", "#f26b6b", "No le interesó", 4, false),
  stage("freezado", "Freezado", "#9ad7ff", "En pausa: retomar más adelante", 5, false),
];

export const STATUS_BY_KEY: Record<ProspectStatus, BoardStage> = Object.fromEntries(STATUSES.map((s) => [s.key, s]));

// Colores para las columnas nuevas (los mismos que propone la API).
export const STAGE_COLORS = ["#b48cff", "#ff9f5a", "#6fd38b", "#ff7fc0", "#e6d36a", "#5fc8e8",
  "#93a1b8", "#6b9cff", "#f5c04a", "#22c7be", "#f26b6b", "#9ad7ff"];
export const MAX_STAGES = 12;

/** Las columnas de una lista, en orden (las de siempre si no trae las suyas). */
export function stagesOf(list: ProspectList | null | undefined): BoardStage[] {
  return list?.stages?.length ? list.stages : STATUSES;
}

/** La columna de entrada: donde caen los nuevos. */
export function entryOf(stages: BoardStage[]): BoardStage {
  return stages.find((s) => s.entry) ?? stages[0];
}

/** Las columnas de "Todas": las de cada lista unidas por clave, en el orden de la primera lista que la tiene. */
export function mergedStages(lists: ProspectList[] | null | undefined): BoardStage[] {
  if (!lists?.length) return STATUSES;
  const out: BoardStage[] = [];
  const seen = new Set<string>();
  for (const list of lists) {
    for (const s of stagesOf(list)) {
      if (!seen.has(s.key)) {
        seen.add(s.key);
        out.push({ ...s, entry: list === lists[0] && s.entry }); // la de entrada es la de la primera lista
      }
    }
  }
  return out;
}

/** Cómo mostrar un estado: su columna en la lista, o la de siempre, o la clave tal cual (una columna que ya no está). */
export function stageInfo(key: ProspectStatus, stages: BoardStage[]): { label: string; color: string | undefined } {
  const found = stages.find((s) => s.key === key) ?? STATUS_BY_KEY[key];
  return { label: found?.label ?? key, color: found?.color };
}

export function daysSince(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const days = Math.floor((now - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "hoy";
  if (days === 1) return "ayer";
  return `hace ${days} días`;
}
