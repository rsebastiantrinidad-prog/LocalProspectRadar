import type { Lead } from "../api";

// Buscador de Mis prospectos. Texto: sin distinguir mayúsculas ni tildes, en nombre, teléfono, notas (todas),
// contactos (mails, redes), dirección y tags. Números (3 dígitos o más, aunque tengan espacios, guiones o paréntesis): se comparan solo los
// dígitos contra cada teléfono del prospecto y de sus notas, así "1678" encuentra "0351 555-1678" y
// "+54 9 351 555 1678"; la dirección no cuenta.

const MIN_DIGITS = 3;
// un número: dígitos con, a lo sumo, un par de separadores entre ellos ("(0351) 555-1678"); una coma, una barra
// o una palabra los separa en dos números distintos
const NUMBER = /\d(?:[ .\-()]{0,2}\d)+/g;

export function plain(text: string): string {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

export function digitsOf(text: string): string {
  return text.replace(/\D/g, "");
}

/** Lo que se escribió, si es un número para buscar entre teléfonos (solo dígitos y separadores, 3 o más). */
export function numberQuery(query: string): string | null {
  if (!/^[\d\s.\-()+]+$/.test(query)) return null;
  const digits = digitsOf(query);
  return digits.length >= MIN_DIGITS ? digits : null;
}

/** Los números que aparecen en un texto, cada uno solo con sus dígitos. */
export function numbersIn(text: string | null | undefined): string[] {
  return (text?.match(NUMBER) ?? []).map(digitsOf).filter((n) => n.length >= MIN_DIGITS);
}

export function matchesQuery(lead: Lead, query: string): boolean {
  const q = query.trim();
  if (!q) return true;
  const digits = numberQuery(q);
  const names = plain(`${lead.name} ${(lead.tags ?? []).join(" ")}`);
  if (digits) {
    const numbers = [digitsOf(lead.phone ?? ""), ...numbersIn(lead.notes_text ?? lead.note),
      ...(lead.contacts ?? []).filter((c) => c.kind === "phone" || c.kind === "whatsapp").map((c) => digitsOf(c.value))];
    return numbers.some((n) => n.includes(digits)) || names.includes(plain(q));
  }
  const contacts = (lead.contacts ?? []).map((c) => `${c.value} ${c.label ?? ""}`).join(" ");
  return plain(`${lead.name} ${lead.phone ?? ""} ${lead.notes_text ?? lead.note ?? ""} ${contacts} ${lead.address ?? ""} ${(lead.tags ?? []).join(" ")}`)
    .includes(plain(q));
}
