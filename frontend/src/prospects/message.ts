import type { Lead } from "../api";

// Mensaje de primer contacto armado con los datos reales del negocio (nombre, rubro y rating como figuran en
// Google Maps). No inventa nada: si un dato falta, la frase que lo usa no va.

export interface Sender {
  name: string;      // quién escribe
  company: string;
}

export const DEFAULT_SENDER: Sender = { name: "Sebastián", company: "Driven By People" };

const CONNECTORS = new Set(["de", "del", "la", "las", "los", "el", "y", "e", "en", "al"]);

/** Nombres cargados todo en mayúsculas ("FERRETERIA SAN LORENZO") pasan a "Ferreteria San Lorenzo"; siglas
 * cortas sin vocales (BP, SRL) quedan igual. Los demás nombres no se tocan. */
export function displayName(name: string): string {
  const letters = name.replace(/[^\p{L}]/gu, "");
  if (letters.length < 4 || letters !== letters.toUpperCase()) return name.trim();
  let first = true;
  return name.trim().replace(/\p{L}+/gu, (word) => {
    const lower = word.toLowerCase();
    const isFirst = first;
    first = false;
    if (!/[aeiouáéíóú]/i.test(word)) return word;               // sigla
    if (!isFirst && CONNECTORS.has(lower)) return lower;
    return lower[0].toUpperCase() + lower.slice(1);
  });
}

/** El rubro como lo muestra Maps ("Ferretería", "Tienda de neumáticos"); si no se leyó, el rubro buscado. */
export function rubro(lead: Lead): string {
  const text = (lead.detected_category || lead.query_category || "").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

export function stars(rating: number): string {
  return rating.toLocaleString("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** "★ 4,6 con 219 reseñas", o null si no tiene reseñas. */
export function ratingText(lead: Lead): string | null {
  if (lead.rating == null || !lead.reviews_count) return null;
  const n = lead.reviews_count;
  return `★ ${stars(lead.rating)} con ${n.toLocaleString("es-AR")} ${n === 1 ? "reseña" : "reseñas"}`;
}

function socialNetwork(url: string | null): string {
  const u = (url ?? "").toLowerCase();
  if (u.includes("instagram")) return "Instagram";
  if (u.includes("facebook")) return "Facebook";
  if (u.includes("wa.me") || u.includes("whatsapp")) return "WhatsApp";
  return "redes sociales";
}

function praise(lead: Lead): string {
  if (lead.rating == null) return "";
  if (lead.rating >= 4.5 && lead.reviews_count >= 50) return " Muy buena reputación: se nota que los clientes los eligen.";
  if (lead.rating >= 4.0 && lead.reviews_count >= 10) return " Tienen buena reputación.";
  return "";
}

function hookAndOffer(lead: Lead): [string, string] {
  switch (lead.website_type) {
    case "none":
      return ["Vi que no tienen página web, así que quien los busca en Google solo encuentra la ficha de Maps.",
        "Les armamos una web simple, con WhatsApp, horarios y ubicación, para que más gente los encuentre y les escriba directo."];
    case "social_media":
      return [`Vi que se manejan por ${socialNetwork(lead.raw_website)}, que ya es un gran paso.`,
        "Les armamos una web simple que sume a eso: que aparezcan mejor en Google y que les escriban directo por WhatsApp."];
    case "aggregator":
      return ["Vi que para estar en internet dependen de una plataforma de terceros.",
        "Les armamos un canal propio (web y WhatsApp) para no depender solo de la plataforma."];
    default:
      return ["Vi que ya tienen su página web.",
        "Los ayudamos a que trabaje más para ustedes: respuestas automáticas por WhatsApp, turnos o pedidos online."];
  }
}

export function suggestedMessage(lead: Lead, sender: Sender = DEFAULT_SENDER): string {
  const who = [sender.name.trim(), sender.company.trim()].filter(Boolean);
  const intro = who.length ? `Soy ${who[0]}${who[1] ? `, de ${who[1]}` : ""}.` : "";
  const details = [rubro(lead), ratingText(lead)].filter(Boolean).join(", ");
  const [hook, offer] = hookAndOffer(lead);
  const missingHours = lead.maps_profile && lead.maps_profile.hours === false
    ? "De paso, vi que en la ficha no figuran los horarios: eso también se lo dejamos resuelto." : "";
  return [
    `Hola, ¿cómo están? ${intro}`.trim(),
    `Estuve viendo la ficha de ${displayName(lead.name)} en Google Maps${details ? ` (${details})` : ""}.${praise(lead)}`,
    hook,
    offer,
    missingHours,
    "¿Les interesa que lo charlemos? Son 15 minutos, sin compromiso.",
  ].filter(Boolean).join("\n\n");
}

/** Número para WhatsApp (formato internacional, sin "+"), solo si es un celular seguro. */
export function whatsappNumber(lead: Lead): string | null {
  const link = (lead.raw_website ?? "").match(/(?:wa\.me\/|phone=)\+?(\d{10,15})/);
  if (link) return link[1];
  const digits = (lead.phone ?? "").replace(/\D/g, "");
  if (/^549\d{10}$/.test(digits)) return digits;
  if (/^54\d{10}$/.test(digits)) return null;              // fijo con código de país
  if (digits.length === 13 && digits.startsWith("0")) {   // 0 + área + 15 + número (ej. 0351 15-555-1234)
    const national = digits.slice(1);
    const at = [2, 3, 4].filter((i) => national.slice(i, i + 2) === "15");
    if (at.length === 1) return `549${national.slice(0, at[0])}${national.slice(at[0] + 2)}`;
  }
  return null; // fijo, o no se puede saber con seguridad
}

export function whatsappUrl(number: string, text: string): string {
  return `https://wa.me/${number}?text=${encodeURIComponent(text)}`;
}
