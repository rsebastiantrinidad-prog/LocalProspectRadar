import type { Lead, SampleReview } from "../api";

// Mensaje de primer contacto, armado con lo que dicen de verdad los clientes del negocio.
//
// El objetivo del primer mensaje no es vender: es que te respondan. Por eso es corto (se lee de una pasada), habla
// de algo genuino del negocio (lo que destacan sus reseñas positivas, si puede con una frase textual de un
// cliente), nombra en una línea lo que falta y termina con una pregunta fácil de contestar. La propuesta va en
// un segundo mensaje, cuando responden. No inventa nada: si un dato falta, la frase que lo usa no va.

export interface Sender {
  name: string;          // quién escribe
  company: string;
  proposalUrl: string;   // la propuesta que se pasa cuando responden
}

export const DEFAULT_SENDER: Sender = { name: "Sebastián", company: "Driven By People", proposalUrl: "https://dbp-fierro.vercel.app/" };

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

const LEGAL = /\s*\b(s\.?\s?a\.?\s?s\.?|s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?|sociedad an[oó]nima)(?=\s|$|,)/gi;
const CITY = /[\s,.]+(c[oó]rdoba|cba)\.?$/i;

/** El nombre como lo diría una persona: sin lo que va entre paréntesis o corchetes, sin "SAS"/"SRL", sin la
 * descripción que algunos agregan después de un guion ("GRADIMAQ SAS - Venta y reparaciones…" → "Gradimaq") y
 * sin la ciudad al final. Si no queda nada razonable, el nombre como está. */
export function shortName(name: string): string {
  let text = name.replace(/\([^)]*\)?|\[[^\]]*\]?/g, " ").replace(/['"«»“”]+/g, "").replace(/\s+/g, " ").trim();
  const parts = text.split(/\s*[-–—|]\s+|\s+[-–—|]\s*|\.\s+/).map((x) => x.trim()).filter(Boolean);
  let picked = false;
  if (parts.length > 1) {
    const chosen = parts.find((x) => x.split(" ").length >= 2) ?? parts[0];
    picked = chosen !== parts[0];
    text = chosen;
  }
  text = text.replace(LEGAL, "").replace(CITY, "").replace(/[\s\-–,.]+$/, "").trim();
  if (text.length < 3) return displayName(name);
  // si quedó la parte de después del guion ("Ferretería- cerrajería La Trejo"), arranca con mayúscula
  return displayName(picked ? text[0].toUpperCase() + text.slice(1) : text);
}

/** El rubro como lo muestra Maps ("Ferretería", "Tienda de neumáticos"); si no se leyó, el rubro buscado. */
export function rubro(lead: Lead): string {
  const text = (lead.detected_category || lead.query_category || "").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

/** "tu ferretería", "tu veterinaria"… cuando el rubro de Maps es una sola palabra de ese tipo; si no, "tu negocio". */
export function yourBusiness(lead: Lead): string {
  const word = (lead.detected_category ?? "").trim().toLowerCase();
  return /^[a-záéíóúñ]+(ería|ía|ia)$/.test(word) ? `tu ${word}` : "tu negocio";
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

// --------------------------------------------------------------------------- qué destacan sus clientes

interface PraiseRule {
  key: string;
  phrase: string;        // cómo se dice en el mensaje
  label: string;         // cómo se muestra en el diálogo
  text: RegExp;          // en el texto de una reseña positiva
  topics: string[];      // temas de Maps que lo confirman (solo los que no son ambiguos)
}

// "precios", "domingo" o "sábado" como tema de Maps no alcanzan: también salen en quejas ("muy caro", "cerrado el
// domingo"). Esos se toman solo de reseñas positivas que lo digan.
const PRAISES: PraiseRule[] = [
  { key: "atencion", phrase: "la atención", label: "La atención",
    text: /atenci[oó]n|atendi|amables?|atent[oa]s|buena gente|buena onda|re bien|tipazos?|genios|crack|predispuest/i,
    topics: ["atención", "atención al cliente", "onda", "trato", "amabilidad"] },
  { key: "surtido", phrase: "que tienen de todo", label: "Que tienen de todo",
    text: /de todo|variedad|surtido|lo que (busques|necesit|pidas|le pidan)|encontr[eé] todo|muy completo/i,
    topics: ["surtido", "variedad", "stock"] },
  { key: "asesoramiento", phrase: "cómo asesoran", label: "Cómo asesoran",
    text: /asesor|explic|ayud|soluciona|conocimiento|entend|paciencia/i,
    topics: ["asesoramiento", "paciencia"] },
  { key: "precios", phrase: "los precios", label: "Los precios",
    text: /buen(os)? precios?|precios? (acordes|bajos|justos)|barat|econ[oó]mic|precio\/calidad|excelente precio|y precios?|precios? y/i,
    topics: [] },
  { key: "horario", phrase: "que están abiertos cuando otros cierran", label: "El horario",
    text: /horarios? extendid|abiert[oa]s? hasta|hasta las? \d+|abren (los )?domingos/i,
    topics: [] },
  { key: "trayectoria", phrase: "los años que llevan", label: "La trayectoria",
    text: /\d+ años|familiar|de toda la vida/i,
    topics: [] },
];

export interface Praise {
  key: string;
  label: string;
  phrase: string;
  reviews: number;       // reseñas positivas que lo mencionan
  mentions: number;      // menciones según los temas de Maps
}

export interface Insights {
  praises: Praise[];     // lo que destacan, de lo más fuerte a lo más débil
  quotes: string[];      // frases textuales de clientes que sirven para citar (la primera es la sugerida)
  positiveReviews: number;
}

function positive(reviews: SampleReview[] | undefined): string[] {
  return (reviews ?? []).filter((r) => (r.stars ?? 0) >= 4 && r.text).map((r) => r.text!);
}

const PICTOGRAPHS = /\p{Extended_Pictographic}|️/gu;
// una cita tiene que elogiar algo ("me atendió Juan" solo no dice nada)...
const PRAISE_WORDS = /excelent|exelent|muy buen|buen[oa]s? (atenci|precio|trato|gente|onda)|bien atendid|recomend|genios?\b|crack|tipazos?|amables?|atent[oa]s|los mejores|lo mejor|10 puntos|10\/10|de todo|re bien|impecable|s[uú]per|profesional|confianza|r[aá]pid|familiar/i;
// ...y no tener chicana: "tienen de todo, menos simpatía" no se le cita al dueño
const BACKHANDED = /\b(menos|pero|aunque|l[aá]stima|salvo|excepto|nunca|igual|no (me|nos|les|lo|la|te)\b)/i;

/** Frases de una reseña que se pueden citar tal cual: cortas, completas (no la que Maps cortó con "…") y sin emojis. */
function quotable(text: string): string[] {
  const parts = text.split(/(?<=[.!?])\s+|\n+/).map((p) => p.trim()).filter(Boolean);
  return parts
    .filter((p, i) => !(i === parts.length - 1 && /…$|\.\.\.$/.test(p)))   // la última, si quedó cortada
    .map((p) => p.replace(PICTOGRAPHS, "").replace(/([!?])\1+/g, "$1").replace(/\s+/g, " ").replace(/[.\s]+$/, "").trim())
    .map((p) => p.replace(/^(y|e|pero|adem[aá]s)\s+/i, ""))
    .map((p) => (p ? p[0].toUpperCase() + p.slice(1) : p))
    .filter((p) => p.length >= 18 && p.length <= 110 && !/\$|pesos|\d{3,}/.test(p) && p !== p.toUpperCase()
      && PRAISE_WORDS.test(p) && !BACKHANDED.test(p));
}

export function insights(lead: Lead): Insights {
  const texts = positive(lead.reputation?.reviews);
  const topics = new Map((lead.reputation?.topics ?? []).map((t) => [t.topic.toLowerCase(), t.count]));
  const praises = PRAISES.map((rule) => ({
    key: rule.key, label: rule.label, phrase: rule.phrase,
    reviews: texts.filter((t) => rule.text.test(t)).length,
    mentions: rule.topics.reduce((sum, t) => sum + (topics.get(t) ?? 0), 0),
  }))
    // una reseña positiva que lo dice pesa más que un tema suelto; un tema necesita varias menciones
    .map((p) => ({ ...p, score: p.reviews * 3 + (p.mentions >= 3 && (lead.rating ?? 0) >= 4 ? 2 : 0) }))
    .filter((p) => p.score >= 2)
    .sort((a, b) => b.score - a.score)
    .map(({ score: _score, ...p }) => p);

  // primero las que dicen más cosas concretas ("excelente atención, buenos precios, trato amable" antes que
  // "muy buena atención"), y entre esas las de largo cómodo para leer de una pasada
  const specificity = (q: string) => PRAISES.filter((r) => r.text.test(q)).length * 10 + Math.min(q.length, 90) / 10;
  const ranked = [...new Set(texts.flatMap(quotable))].sort((a, b) => specificity(b) - specificity(a));
  return { praises, quotes: ranked.slice(0, 4), positiveReviews: texts.length };
}

// --------------------------------------------------------------------------- el mensaje

function socialNetwork(url: string | null): string {
  const u = (url ?? "").toLowerCase();
  if (u.includes("instagram")) return "Instagram";
  if (u.includes("facebook")) return "Facebook";
  if (u.includes("wa.me") || u.includes("whatsapp")) return "WhatsApp";
  return "redes";
}

function joinPhrases(phrases: string[]): string {
  return phrases.length > 1 ? `${phrases.slice(0, -1).join(", ")} y ${phrases[phrases.length - 1]}` : phrases[0] ?? "";
}

function goodReputation(lead: Lead): boolean {
  return lead.rating != null && lead.rating >= 4.3 && lead.reviews_count >= 30;
}

/** Lo genuino del negocio: una frase de un cliente, lo que más destacan o, si no hay más, su rating. */
function aboutThem(lead: Lead, info: Insights, quote: string | null): string {
  const name = shortName(lead.name);
  const rating = lead.rating != null && lead.reviews_count
    ? `${stars(lead.rating)} ★ en ${lead.reviews_count.toLocaleString("es-AR")} ${lead.reviews_count === 1 ? "reseña" : "reseñas"}` : null;
  if (quote) {
    const tail = goodReputation(lead) && rating ? ` Con ${rating}, se nota que te recomiendan.` : "";
    return `Estuve leyendo las reseñas de ${name} en Google y hay una que lo dice todo: «${quote}».${tail}`;
  }
  const praised = info.praises.slice(0, 2).map((p) => p.phrase);
  if (praised.length && rating) return `Estuve viendo ${name} en Google: ${rating}, y lo que más destacan tus clientes es ${joinPhrases(praised)}.`;
  if (praised.length) return `Estuve viendo ${name} en Google y lo que más destacan tus clientes es ${joinPhrases(praised)}.`;
  if (rating && goodReputation(lead) && (lead.rating ?? 0) >= 4.5) return `Estuve viendo ${name} en Google: ${rating}, y eso no se consigue fácil.`;
  if (rating && (lead.rating ?? 0) >= 4) return `Estuve viendo ${name} en Google: ${rating}.`;
  return `Encontré ${name} en Google Maps.`;
}

/** Lo que falta, en una línea y sin criticar. */
function gap(lead: Lead): string {
  const hours = lead.maps_profile && lead.maps_profile.hours === false ? " Además, en la ficha no figuran los horarios." : "";
  switch (lead.website_type) {
    case "none":
      return `Lo que no encontré es una página donde quien te busca vea qué tenés y te escriba directo.${hours}`;
    case "social_media":
      return `Vi que te movés por ${socialNetwork(lead.raw_website)}, pero no encontré una página propia donde te encuentren desde Google.${hours}`;
    case "aggregator":
      return `Vi que hoy dependés de una plataforma de terceros para estar en internet.${hours}`;
    default:
      return hours ? hours.trim().replace(/^Además, en/, "Vi que en") : "";
  }
}

function ask(lead: Lead): string {
  if (lead.website_type === "custom_domain") return "Tengo un par de ideas para que te consulten más por WhatsApp. ¿Te las paso por acá?";
  return `¿Te muestro cómo podría verse ${yourBusiness(lead)} con eso resuelto? Es sin costo y te lo paso por acá.`;
}

/** Primer mensaje: corto, sobre ellos, con una pregunta fácil de contestar. `quote` elige otra cita (null = sin cita). */
export function suggestedMessage(lead: Lead, sender: Sender = DEFAULT_SENDER, quote?: string | null): string {
  const info = insights(lead);
  const chosen = quote === undefined ? info.quotes[0] ?? null : quote;
  const who = sender.name.trim()
    ? `Soy ${sender.name.trim()}${sender.company.trim() ? `, de ${sender.company.trim()}` : ""}.` : "";
  return [
    `Hola, ¿cómo andás? ${who}`.trim(),
    aboutThem(lead, info, chosen),
    gap(lead),
    ask(lead),
  ].filter(Boolean).join("\n\n");
}

/** Segundo mensaje, cuando responden: el link de la propuesta y el próximo paso. */
export function proposalMessage(lead: Lead, sender: Sender = DEFAULT_SENDER): string {
  const url = sender.proposalUrl.trim();
  return [
    url ? `¡Buenísimo! Te paso la propuesta: ${url}` : "¡Buenísimo! Te paso la propuesta.",
    `Ahí ves qué incluye y cómo funciona. Si te sirve, armo una vista previa con los datos de ${shortName(lead.name)}, sin costo, y la vemos juntos.`,
  ].join("\n\n");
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
