import type { AppConfig, Lead, RunStatus, Search } from "../api";
import { num, pct } from "../format";
import { defaultForm, type FormState } from "./SearchForm";
import { WEB, WEB_ORDER } from "./web";

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

const SEARCH_STATUS: Record<RunStatus, { label: string; chip: string }> = {
  running: { label: "En curso", chip: "teal" },
  done: { label: "Terminada", chip: "blue" },
  stopped: { label: "Detenida", chip: "yellow" },
  error: { label: "Con error", chip: "red" },
};

export function SearchStatusChip({ status }: { status: RunStatus }) {
  return <span className={`chip ${SEARCH_STATUS[status].chip}`}>{SEARCH_STATUS[status].label}</span>;
}

export function categoriesText(categories: string[], max = 4): string {
  return categories.length > max ? `${categories.slice(0, max).join(", ")} y ${categories.length - max} más` : categories.join(", ");
}

// Ficha corta del negocio para el mapa. Se arma con nodos (no con HTML) porque los textos vienen de Maps.
export function popupFor(lead: Lead): HTMLElement {
  const el = (tag: string, text?: string, className?: string) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const link = (text: string, href: string) => {
    const a = el("a", text) as HTMLAnchorElement;
    a.href = href;
    a.target = "_blank";
    a.rel = "noreferrer";
    return a;
  };
  const box = el("div", undefined, "map-popup");
  box.append(el("strong", lead.name), el("div", WEB[lead.website_type].label, `popup-web ${lead.website_type}`));
  if (lead.raw_website) box.append(link(lead.raw_website.replace(/^https?:\/\/(www\.)?/, "").slice(0, 40), lead.raw_website));
  const facts = [
    lead.rating != null ? `★ ${lead.rating.toLocaleString("es-AR")} (${num(lead.reviews_count)} reseñas)` : null,
    lead.reputation?.total ? `${pct(lead.reputation.negative_ratio)} de quejas` : null,
    lead.phone,
  ].filter(Boolean) as string[];
  for (const f of facts) box.append(el("div", f, "popup-fact"));
  if (lead.maps_url) box.append(link("Abrir en Google Maps", lead.maps_url));
  return box;
}

export function Legend() {
  return (
    <div className="map-legend" aria-label="Referencias">
      {WEB_ORDER.map((t) => (
        <span key={t}><i style={{ background: WEB[t].color }} />{WEB[t].label}</span>
      ))}
    </div>
  );
}

// Los parámetros de una búsqueda hecha, cargados en el formulario ("Repetir esta búsqueda").
export function formFromSearch(search: Search, config: AppConfig | null): FormState | null {
  const p = search.params;
  if (p.lat == null || p.lon == null) return null; // zona en texto: no tiene coordenada
  const all = config?.default_categories ?? [];
  const isAll = all.length > 0 && search.categories.length === all.length && all.every((c) => search.categories.includes(c));
  return {
    ...defaultForm(config),
    coord: `${p.lat}, ${p.lon}`,
    radiusKm: p.radius_km ?? 2, // 0 es válido: una sola búsqueda en el punto
    categories: isAll ? [] : search.categories,
    limit: p.limit ?? 50,
    minReviews: p.min_reviews ?? 0,
    maxReviews: p.max_reviews ?? null,
    minRating: p.min_rating ?? null,
    maxRating: p.max_rating ?? null,
    stepKm: p.step_km ?? 1.2,
    zoom: p.zoom ?? 15,
  };
}

/** Los rangos de reseñas y estrellas de una búsqueda, para mostrarlos ("60 a 250 reseñas · 3,5 a 4,5 ★").
 * Vacío si no tuvo filtros. */
export function reviewRangeText(p: { min_reviews?: number; max_reviews?: number | null; min_rating?: number | null; max_rating?: number | null }): string {
  const min = p.min_reviews ?? 0, max = p.max_reviews ?? null;
  const reviews = max != null ? (min ? `${min} a ${max} reseñas` : `hasta ${max} reseñas`) : min ? `${min} reseñas o más` : "";
  const star = (n: number) => n.toLocaleString("es-AR");
  const lo = p.min_rating ?? null, hi = p.max_rating ?? null;
  const rating = lo != null && hi != null ? `${star(lo)} a ${star(hi)} ★` : lo != null ? `${star(lo)} ★ o más` : hi != null ? `hasta ${star(hi)} ★` : "";
  return [reviews, rating].filter(Boolean).join(" · ");
}

// Borrador del formulario: "Repetir esta búsqueda" lo deja acá y la pantalla Buscar lo toma al abrirse.
let draft: FormState | null = null;
export function setDraft(form: FormState): void {
  draft = form;
}
export function takeDraft(): FormState | null {
  const d = draft;
  draft = null;
  return d;
}
