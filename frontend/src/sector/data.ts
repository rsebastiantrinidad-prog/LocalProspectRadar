// Filtros, cruces y lecturas del panel del sector. Todo se calcula en el navegador sobre lo que devuelve
// /api/sector/dashboard, así filtrar es instantáneo y todos los gráficos muestran el mismo recorte.

import { failed, type DashboardData, type DashBusiness, type SectorContext } from "../api";

// --------------------------------------------------------------------------- dolores y soluciones

// Temas que se pueden atacar con herramientas digitales (lo que vende una agencia de web/automatización).
export const SOLVABLE = new Set(["comunicacion", "espera", "organizacion", "precios", "honestidad", "posventa"]);

export interface Family {
  key: string;
  title: string;
  themes: string[];
  solution: string;
  solvable: boolean;
}

// Lectura sugerida: a qué tipo de solución apunta cada grupo de dolores. Es una guía para pensar la
// propuesta, no una conclusión del modelo.
export const FAMILIES: Family[] = [
  { key: "atencion", title: "Atención y respuesta", themes: ["comunicacion"], solvable: true,
    solution: "WhatsApp con respuestas automáticas, chatbot o centralita: que ninguna consulta quede sin contestar." },
  { key: "turnos", title: "Turnos y esperas", themes: ["espera", "organizacion"], solvable: true,
    solution: "Turnos online con recordatorios y aviso de demoras; agenda ordenada." },
  { key: "precios", title: "Precios y transparencia", themes: ["precios", "honestidad"], solvable: true,
    solution: "Precios y presupuestos a la vista (web o catálogo) y condiciones claras antes de cobrar." },
  { key: "reclamos", title: "Reclamos y posventa", themes: ["posventa"], solvable: true,
    solution: "Un canal de reclamos con seguimiento hasta resolverlos." },
  { key: "operacion", title: "Trato y calidad del servicio", themes: ["trato", "calidad", "negligencia", "higiene"], solvable: false,
    solution: "Procesos internos y capacitación del equipo: la tecnología ayuda poco." },
];

// --------------------------------------------------------------------------- filtros

export type Period = "all" | "24m" | "12m" | "6m";
export type WebFilter = "all" | "sin" | "con";

export interface Filters {
  sectors: string[];     // vacío = todos
  period: Period;
  stars: number[];       // vacío = 1 a 3★
  web: WebFilter;
  minGravity: 1 | 2 | 3;
  theme: string | null;
}

export const EMPTY_FILTERS: Filters = { sectors: [], period: "all", stars: [], web: "all", minGravity: 1, theme: null };

export const PERIODS: { key: Period; label: string; months: number | null }[] = [
  { key: "all", label: "Todo", months: null },
  { key: "24m", label: "Últimos 2 años", months: 24 },
  { key: "12m", label: "Último año", months: 12 },
  { key: "6m", label: "Últimos 6 meses", months: 6 },
];

export function monthsAgo(n: number, now = new Date()): string {
  const d = new Date(now.getFullYear(), now.getMonth() - n + 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** Sin sitio propio = sin web, solo redes o agregador. null = el buscador no tiene el dato. */
export function ownSite(b: DashBusiness): boolean | null {
  return b.website_type == null ? null : b.website_type === "custom_domain";
}

export interface Problem { theme: string; problem: string; gravity: number }
export interface Rev { id: string; lead: string; stars: number; month: string | null; replied: boolean; problems: Problem[] }

export interface Slice {
  businesses: DashBusiness[];       // negocios del recorte con al menos una reseña
  byId: Map<string, DashBusiness>;
  reviews: Rev[];
  byBusiness: Map<string, Rev[]>;
  since: string | null;
  sectors: string[];
  asOf: string | null; // hasta qué día llegan los datos del recorte (la descarga más reciente)
}

export function slice(data: DashboardData, f: Filters, now = new Date()): Slice {
  const months = PERIODS.find((p) => p.key === f.period)?.months ?? null;
  const since = months ? monthsAgo(months, now) : null;
  const candidates = new Map(
    data.businesses
      .filter((b) => (!f.sectors.length || f.sectors.includes(b.sector))
        && (f.web === "all" || ownSite(b) === (f.web === "con")))
      .map((b) => [b.id, b]),
  );
  const reviews: Rev[] = [];
  const byBusiness = new Map<string, Rev[]>();
  for (const [id, lead, stars, month, replied, raw] of data.reviews) {
    if (!candidates.has(lead)) continue;
    if (since && (!month || month < since)) continue;
    if (f.stars.length && !f.stars.includes(stars)) continue;
    const rev: Rev = {
      id, lead, stars, month, replied,
      problems: raw.filter((p) => p[2] >= f.minGravity).map(([theme, problem, gravity]) => ({ theme, problem, gravity })),
    };
    reviews.push(rev);
    byBusiness.set(lead, [...(byBusiness.get(lead) ?? []), rev]);
  }
  const businesses = [...byBusiness.keys()].map((id) => candidates.get(id)!);
  const fetched = businesses.map((b) => b.fetched_at).filter(Boolean).sort() as string[];
  return {
    businesses, byId: new Map(businesses.map((b) => [b.id, b])), reviews, byBusiness, since,
    sectors: [...new Set(businesses.map((b) => b.sector))].sort((a, b) => a.localeCompare(b, "es")),
    asOf: fetched.length ? fetched[fetched.length - 1] : null,
  };
}

const mentions = (r: Rev, test: (p: Problem) => boolean) => r.problems.some(test);
const share = (n: number, d: number) => (d ? n / d : 0);

// --------------------------------------------------------------------------- indicadores

export function kpis(s: Slice) {
  const n = s.reviews.length;
  return {
    businesses: s.businesses.length,
    reviews: n,
    withProblems: share(s.reviews.filter((r) => r.problems.length).length, n),
    solvable: share(s.reviews.filter((r) => mentions(r, (p) => SOLVABLE.has(p.theme))).length, n),
    unanswered: share(s.reviews.filter((r) => !r.replied).length, n),
    severe: share(s.reviews.filter((r) => mentions(r, (p) => p.gravity >= 3)).length, n),
  };
}

// --------------------------------------------------------------------------- tema × rubro

export function heatmap(s: Slice, themes: { key: string; title: string }[]) {
  const sectorReviews = new Map<string, Rev[]>();
  for (const r of s.reviews) {
    const sector = s.byId.get(r.lead)!.sector;
    sectorReviews.set(sector, [...(sectorReviews.get(sector) ?? []), r]);
  }
  const rows = themes.filter((t) => t.key !== "otro").map((t) => ({
    theme: t.key, title: t.title,
    cells: s.sectors.map((sector) => {
      const revs = sectorReviews.get(sector) ?? [];
      const hits = revs.filter((r) => mentions(r, (p) => p.theme === t.key)).length;
      return { sector, value: share(hits, revs.length), hits, total: revs.length };
    }),
  }));
  const overall = (theme: string) => share(s.reviews.filter((r) => mentions(r, (p) => p.theme === theme)).length, s.reviews.length);
  rows.sort((a, b) => overall(b.theme) - overall(a.theme));
  return { sectors: s.sectors, rows };
}

// --------------------------------------------------------------------------- dolores más extendidos

export interface ProblemStat { theme: string; problem: string; reviews: number; businesses: number; share: number; severe: number; leads: string[] }

export function topProblems(s: Slice, theme: string | null, limit = 12): ProblemStat[] {
  const stats = new Map<string, { theme: string; problem: string; reviews: Set<string>; leads: Set<string>; severe: Set<string> }>();
  for (const r of s.reviews) {
    for (const p of r.problems) {
      if (theme && p.theme !== theme) continue;
      const key = `${p.theme}|${p.problem}`;
      const st = stats.get(key) ?? { theme: p.theme, problem: p.problem, reviews: new Set(), leads: new Set(), severe: new Set() };
      st.reviews.add(r.id);
      st.leads.add(r.lead);
      if (p.gravity >= 3) st.severe.add(r.id);
      stats.set(key, st);
    }
  }
  return [...stats.values()]
    .map((st) => ({ theme: st.theme, problem: st.problem, reviews: st.reviews.size, businesses: st.leads.size,
      share: share(st.leads.size, s.businesses.length), severe: st.severe.size, leads: [...st.leads] }))
    .filter((p) => p.reviews >= 2) // un caso suelto no es un patrón
    .sort((a, b) => b.businesses - a.businesses || b.reviews - a.reviews || a.problem.localeCompare(b.problem, "es"))
    .slice(0, limit);
}

// --------------------------------------------------------------------------- evolución

const QUARTER = (m: string) => `${m.slice(0, 4)} T${Math.floor((Number(m.slice(5, 7)) - 1) / 3) + 1}`;

const TREND_MONTHS = 24; // reseñas viejas y sueltas aplastarían el gráfico: se muestran los últimos 2 años con datos

/** Último día de un período ("2026-10" o "2026 T4"), como AAAA-MM-DD. */
export function periodEnd(key: string): string {
  const y = Number(key.slice(0, 4));
  const m = key.includes("T") ? Number(key.slice(key.indexOf("T") + 1)) * 3 : Number(key.slice(5, 7));
  return `${y}-${String(m).padStart(2, "0")}-${String(new Date(y, m, 0).getDate()).padStart(2, "0")}`;
}

export interface TrendBucket { key: string; total: number; hits: number; partial: boolean }

export function trend(s: Slice, theme: string | null) {
  const all = s.reviews.map((r) => r.month).filter(Boolean).sort() as string[];
  if (!all.length) return { buckets: [] as TrendBucket[], unit: "mes" as const, capped: false, asOf: s.asOf };
  const [ly, lm] = all[all.length - 1].split("-").map(Number);
  const start = monthsAgo(TREND_MONTHS, new Date(ly, lm - 1, 15));
  const months = all.filter((m) => m >= start);
  const capped = months.length < all.length;
  const [y0, m0] = months[0].split("-").map(Number);
  const [y1, m1] = months[months.length - 1].split("-").map(Number);
  const span = (y1 - y0) * 12 + (m1 - m0) + 1;
  const quarterly = span > 18; // con períodos largos, por mes queda demasiado ruidoso
  const bucketOf = (m: string) => (quarterly ? QUARTER(m) : m);
  const keys: string[] = [];
  // todos los períodos entre el primero y el último, aunque estén vacíos
  for (let i = 0; i < span; i++) {
    const total = m0 - 1 + i;
    const key = bucketOf(`${y0 + Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, "0")}`);
    if (keys[keys.length - 1] !== key) keys.push(key);
  }
  const test = theme ? (p: Problem) => p.theme === theme : (p: Problem) => SOLVABLE.has(p.theme);
  // el último período está "en curso" si los datos se descargaron antes de que terminara: tiene menos
  // reseñas porque faltan días, no porque haya menos quejas
  const buckets: TrendBucket[] = keys.map((key, i) => ({
    key, total: 0, hits: 0, partial: i === keys.length - 1 && s.asOf != null && s.asOf < periodEnd(key),
  }));
  const index = new Map(keys.map((k, i) => [k, i]));
  for (const r of s.reviews) {
    if (!r.month || r.month < start) continue;
    const b = buckets[index.get(bucketOf(r.month))!];
    b.total += 1;
    if (mentions(r, test)) b.hits += 1;
  }
  return { buckets, unit: quarterly ? ("trimestre" as const) : ("mes" as const), capped, asOf: s.asOf };
}

// --------------------------------------------------------------------------- composición (gráficos circulares)

export interface Part { key: string; label: string; value: number }

/** Partes de un todo, para los gráficos circulares: cada reseña (o negocio) cae en una sola parte. */
export function compositions(s: Slice) {
  const solv = { resoluble: 0, operacion: 0, ninguno: 0 };
  const stars = [0, 0, 0];
  const gravity = [0, 0, 0];
  for (const r of s.reviews) {
    if (mentions(r, (p) => SOLVABLE.has(p.theme))) solv.resoluble += 1;
    else if (r.problems.length) solv.operacion += 1;
    else solv.ninguno += 1;
    if (r.stars >= 1 && r.stars <= 3) stars[r.stars - 1] += 1;
    if (r.problems.length) gravity[Math.max(...r.problems.map((p) => p.gravity)) - 1] += 1;
  }
  const web = { none: 0, partial: 0, own: 0, unknown: 0 };
  for (const b of s.businesses) {
    if (b.website_type == null) web.unknown += 1;
    else if (b.website_type === "none") web.none += 1;
    else if (b.website_type === "custom_domain") web.own += 1;
    else web.partial += 1;
  }
  const parts = {
    solvable: [
      { key: "resoluble", label: "Con dolores resolubles", value: solv.resoluble },
      { key: "operacion", label: "Solo trato o calidad", value: solv.operacion },
      { key: "ninguno", label: "Sin problema concreto", value: solv.ninguno },
    ],
    web: [
      { key: "none", label: "Sin web", value: web.none },
      { key: "partial", label: "Solo redes o agregador", value: web.partial },
      { key: "own", label: "Web propia", value: web.own },
      { key: "unknown", label: "Sin dato", value: web.unknown },
    ],
    stars: [1, 2, 3].map((n) => ({ key: String(n), label: `${n}★`, value: stars[n - 1] })),
    gravity: [
      { key: "1", label: "Leve", value: gravity[0] },
      { key: "2", label: "Seria", value: gravity[1] },
      { key: "3", label: "Muy grave", value: gravity[2] },
    ],
  };
  return parts satisfies Record<string, Part[]>;
}

// --------------------------------------------------------------------------- datos públicos

/** Dónde está cada rubro: el centro (mediana) de sus negocios con ubicación. */
export function sectorCenters(businesses: DashBusiness[]): { sector: string; lat: number | null; lon: number | null }[] {
  const median = (xs: number[]) => {
    const v = [...xs].sort((a, b) => a - b);
    if (!v.length) return null;
    return v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
  };
  const sectors = [...new Set(businesses.map((b) => b.sector))].sort((a, b) => a.localeCompare(b, "es"));
  return sectors.map((sector) => {
    const located = businesses.filter((b) => b.sector === sector && b.lat != null && b.lon != null);
    return { sector, lat: median(located.map((b) => b.lat!)), lon: median(located.map((b) => b.lon!)) };
  });
}

// --------------------------------------------------------------------------- negocios

export interface BusinessStat {
  business: DashBusiness;
  reviews: number;
  solvable: number;          // share de sus reseñas negativas con dolores resolubles
  severe: number;
  topProblem: string | null;
  unanswered: number;
}

export function businessStats(s: Slice): BusinessStat[] {
  return s.businesses.map((b) => {
    const revs = s.byBusiness.get(b.id) ?? [];
    const counts = new Map<string, number>();
    for (const r of revs) for (const p of new Set(r.problems.map((x) => x.problem))) counts.set(p, (counts.get(p) ?? 0) + 1);
    const top = [...counts.entries()].sort((a, b) => b[1] - a[1])[0];
    return {
      business: b, reviews: revs.length,
      solvable: share(revs.filter((r) => mentions(r, (p) => SOLVABLE.has(p.theme))).length, revs.length),
      severe: share(revs.filter((r) => mentions(r, (p) => p.gravity >= 3)).length, revs.length),
      topProblem: top ? top[0] : null,
      unanswered: share(revs.filter((r) => !r.replied).length, revs.length),
    };
  });
}

// --------------------------------------------------------------------------- oportunidades

export function opportunities(s: Slice) {
  return FAMILIES.map((fam) => {
    const leads = new Set<string>();
    let reviews = 0;
    const problems = new Map<string, number>();
    for (const r of s.reviews) {
      const hits = r.problems.filter((p) => fam.themes.includes(p.theme));
      if (!hits.length) continue;
      reviews += 1;
      leads.add(r.lead);
      for (const p of new Set(hits.map((h) => `${h.theme}|${h.problem}`))) problems.set(p, (problems.get(p) ?? 0) + 1);
    }
    const noSite = [...leads].filter((id) => ownSite(s.byId.get(id)!) === false).length;
    return {
      ...fam, businesses: leads.size, share: share(leads.size, s.businesses.length), reviews,
      reviewShare: share(reviews, s.reviews.length), noSite, leads: [...leads],
      top: [...problems.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, n]) => {
        const [theme, problem] = k.split("|");
        return { theme, problem, reviews: n };
      }),
    };
  });
}

// --------------------------------------------------------------------------- lecturas automáticas

export interface Insight {
  kind: "pain" | "severe" | "solvable" | "reputation" | "sector" | "trend" | "prospects" | "sample" | "prices" | "market";
  text: string;
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

export function insights(s: Slice, themes: { key: string; title: string }[], f: Filters): Insight[] {
  const out: Insight[] = [];
  const title = (key: string) => themes.find((t) => t.key === key)?.title.toLowerCase() ?? key;
  const k = kpis(s);
  if (!s.reviews.length) return out;
  if (s.reviews.length < 30) {
    out.push({ kind: "sample", text: `Muestra chica: ${s.reviews.length} reseñas negativas. Tomá estas lecturas como pistas, no como conclusiones.` });
  }

  const [top] = topProblems(s, f.theme, 1);
  if (top) {
    out.push({ kind: "pain", text: s.businesses.length === 1
      ? `El dolor más repetido es «${top.problem}»: aparece en ${top.reviews} de sus ${s.reviews.length} reseñas negativas.`
      : `El dolor más extendido es «${top.problem}»: aparece en ${top.businesses} de ${s.businesses.length} negocios (${pct(top.share)}), en ${top.reviews} reseñas.` });
  }

  const themeStats = themes.filter((t) => t.key !== "otro").map((t) => {
    const hits = s.reviews.filter((r) => mentions(r, (p) => p.theme === t.key));
    const severe = hits.filter((r) => mentions(r, (p) => p.theme === t.key && p.gravity >= 3));
    return { key: t.key, hits: hits.length, severe: share(severe.length, hits.length) };
  });
  const worst = themeStats.filter((t) => t.hits >= 5).sort((a, b) => b.severe - a.severe)[0];
  if (worst && worst.severe >= 0.2) {
    out.push({ kind: "severe", text: `Lo más grave está en ${title(worst.key)}: ${pct(worst.severe)} de esas quejas son muy graves (daño, estafa o riesgo).` });
  }

  const opp = opportunities(s).filter((o) => o.solvable).sort((a, b) => b.reviewShare - a.reviewShare);
  if (opp[0]?.reviews) {
    out.push({ kind: "solvable", text: `${pct(k.solvable)} de las reseñas negativas hablan de dolores que se resuelven con herramientas digitales; el principal es ${opp[0].title.toLowerCase()} (${pct(opp[0].reviewShare)}).` });
  }

  const prospects = businessStats(s).filter((b) => ownSite(b.business) === false && b.solvable > 0);
  if (prospects.length) {
    out.push({ kind: "prospects", text: `${prospects.length} ${prospects.length === 1 ? "negocio sin web propia tiene" : "negocios sin web propia tienen"} quejas de atención, turnos o precios: son prospectos con un problema concreto para resolver.` });
  }

  if (k.unanswered >= 0.5) {
    out.push({ kind: "reputation", text: `${pct(k.unanswered)} de las reseñas negativas no tienen respuesta del dueño: hay lugar para ofrecer gestión de la reputación online.` });
  }

  if (s.sectors.length >= 2) {
    const hm = heatmap(s, themes);
    let best: { title: string; hi: { sector: string; value: number }; lo: { sector: string; value: number } } | null = null;
    for (const row of hm.rows) {
      const cells = row.cells.filter((c) => c.total >= 10);
      if (cells.length < 2) continue;
      const hi = cells.reduce((a, b) => (b.value > a.value ? b : a));
      const lo = cells.reduce((a, b) => (b.value < a.value ? b : a));
      if (!best || hi.value - lo.value > best.hi.value - best.lo.value) best = { title: row.title, hi, lo };
    }
    if (best && best.hi.value - best.lo.value >= 0.1) {
      out.push({ kind: "sector", text: `${best.title} pesa mucho más en ${best.hi.sector} (${pct(best.hi.value)} de las quejas) que en ${best.lo.sector} (${pct(best.lo.value)}).` });
    }
  }

  const cut = monthsAgo(12);
  const recent = s.reviews.filter((r) => r.month && r.month >= cut);
  const before = s.reviews.filter((r) => r.month && r.month < cut);
  if (recent.length >= 10 && before.length >= 10) {
    const test = f.theme ? (p: Problem) => p.theme === f.theme : (p: Problem) => SOLVABLE.has(p.theme);
    const a = share(before.filter((r) => mentions(r, test)).length, before.length);
    const b = share(recent.filter((r) => mentions(r, test)).length, recent.length);
    if (Math.abs(b - a) >= 0.1) {
      const what = f.theme ? `las quejas de ${title(f.theme)}` : "los dolores resolubles";
      out.push({ kind: "trend", text: `En el último año ${b > a ? "crecieron" : "bajaron"} ${what}: de ${pct(a)} a ${pct(b)} de las reseñas negativas.` });
    }
  }
  return out;
}

// --------------------------------------------------------------------------- lecturas con datos públicos

const points = (x: number) => `${Math.abs(Math.round(x * 100))} puntos`;
const upper = (text: string) => (text ? text[0].toUpperCase() + text.slice(1) : text);

/** Lecturas que cruzan las reseñas de cada rubro con los datos públicos de su zona. */
export function publicInsights(s: Slice, contexts: SectorContext[]): Insight[] {
  const out: Insight[] = [];
  for (const c of contexts) {
    if (!s.sectors.includes(c.sector)) continue;
    const revs = s.reviews.filter((r) => s.byId.get(r.lead)?.sector === c.sector);
    const p = c.precios;
    if (p && !failed(p) && p.yoy != null && p.yoy_general != null && revs.length) {
      const gap = p.yoy - p.yoy_general;
      const price = share(revs.filter((r) => mentions(r, (x) => x.theme === "precios")).length, revs.length);
      const versus = Math.abs(gap) < 0.03 ? "en línea con" : gap > 0 ? `${points(gap)} por encima de` : `${points(gap)} por debajo de`;
      out.push({ kind: "prices", text: `${upper(c.sector)}: según el INDEC, ${p.chapter.toLowerCase()} subió ${pct(p.yoy)} en el último año (${p.region}), ${versus} la inflación general (${pct(p.yoy_general)}). ${pct(price)} de sus reseñas negativas se quejan de precios o cobros.` });
    }
    const m = c.mercado;
    if (m && !failed(m)) {
      const analyzed = s.businesses.filter((b) => b.sector === c.sector).length;
      const delta = m.prev_establishments != null ? m.establishments - m.prev_establishments : null;
      const change = delta == null || delta === 0 ? "" : ` (${delta > 0 ? "+" : ""}${delta} contra ${m.prev_year})`;
      const size = m.employees_per_establishment != null ? `, con ${m.employees_per_establishment.toLocaleString("es-AR")} empleados en promedio` : "";
      out.push({ kind: "market", text: `${upper(c.sector)}: en ${m.department} hay ${m.establishments} locales del rubro con empleados registrados en ${m.year}${change}${size}. Analizaste ${analyzed}.` });
    }
  }
  return out;
}
