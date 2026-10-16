import type { Lead } from "../api";

/** Advertencia antes de quitar un prospecto: borra también sus notas y su historial, y no se puede deshacer. */
export function removeWarning(lead: Lead): string {
  const notes = lead.notes_count ?? 0;
  const lost = notes > 0 ? `su estado, su historial y ${notes === 1 ? "su nota" : `sus ${notes} notas`}` : "su estado y su historial";
  return `¿Quitar "${lead.name}" de Mis prospectos?\n\nSe borran ${lost}. Esta acción es irreversible.\n\n`
    + "El negocio sigue disponible en la búsqueda donde apareció, pero vuelve a empezar de cero si lo guardás otra vez.";
}
