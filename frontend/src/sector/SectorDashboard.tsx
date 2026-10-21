import { useCallback, useEffect, useMemo, useState } from "react";

import {
  api, failed, type ContextResponse, type DashboardData, type EvidenceQuote, type PublicSource, type SectorContext,
} from "../api";
import { SortableHead, useSort, type Column } from "../components/sortable";
import { Alert, Spinner } from "../components/ui";
import { capitalize, date, monthYear, num, plural } from "../format";
import { Stars } from "../deep/labels";
import { ListPicker, pickList, rememberList, useLists } from "../prospects/lists";
import { WEB, WEB_ORDER } from "../search/web";
import { ChartCard, Donut, Heatmap, HBars, IndexChart, ORDINAL, Scatter, TrendChart, VIZ } from "./charts";
import {
  businessStats, compositions, EMPTY_FILTERS, FAMILIES, heatmap, insights, kpis, opportunities, ownSite, PERIODS,
  publicInsights, sectorCenters, slice, topProblems, trend,
  type BusinessStat, type Filters, type Insight, type Part, type Slice,
} from "./data";

const BIZ_COLUMNS: Column<BusinessStat>[] = [
  { key: "name", label: "Negocio", value: (b) => b.business.name },
  { key: "web", label: "Web", value: (b) => (b.business.website_type ? WEB_ORDER.indexOf(b.business.website_type) : null), title: "Sin web primero, dominio propio al final" },
  { key: "rating", label: "Rating", value: (b) => b.business.rating, align: "right", firstDir: "desc" },
  { key: "complaints", label: "% quejas", value: (b) => b.business.negative_ratio, align: "right", firstDir: "desc", title: "Reseñas de 1 y 2★ sobre el total, en Google" },
  { key: "reviews", label: "Reseñas leídas", value: (b) => b.reviews, align: "right", firstDir: "desc" },
  { key: "solvable", label: "% resolubles", value: (b) => b.solvable, align: "right", firstDir: "desc", title: "De sus reseñas negativas, cuántas hablan de dolores que se resuelven con herramientas digitales" },
  { key: "pain", label: "Dolor principal", value: (b) => b.topProblem },
];
const NO_ROWS: BusinessStat[] = [];

const pct = (x: number) => `${Math.round(x * 100)}%`;
const signedPct = (x: number) => `${x > 0 ? "+" : ""}${Math.round(x * 100)}%`;
const pctCell = (x: number) => ({ display: pct(x), value: x });
const partRows = (parts: Part[]) => {
  const total = parts.reduce((n, p) => n + p.value, 0) || 1;
  return parts.map((p) => [p.label, p.value, pctCell(p.value / total)]);
};

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// --------------------------------------------------------------------------- datos públicos (qué cruzar)

const PUBLIC_OPTIONS: { key: PublicSource; label: string; hint: string }[] = [
  { key: "precios", label: "Precios del rubro (INDEC)", hint: "IPC por región y capítulo: cuánto subieron los precios del rubro contra la inflación general" },
  { key: "mercado", label: "Mercado en la zona (CEP XXI)", hint: "Cuántos locales del rubro con empleados registrados hay en el departamento" },
];
const PUBLIC_KEY = "lpr.sector.public";

function loadPublic(): PublicSource[] {
  try {
    const v = JSON.parse(localStorage.getItem(PUBLIC_KEY) ?? "[]");
    return Array.isArray(v) ? PUBLIC_OPTIONS.map((o) => o.key).filter((k) => v.includes(k)) : [];
  } catch {
    return [];
  }
}

function savePublic(v: PublicSource[]) {
  try {
    localStorage.setItem(PUBLIC_KEY, JSON.stringify(v));
  } catch {
    // sin almacenamiento: la elección dura lo que la pestaña
  }
}

// --------------------------------------------------------------------------- evidencia (citas)

interface EvidenceQuery { title: string; subtitle: string; leads: string[]; theme?: string | null; problem?: string | null }

// La misma cita puede respaldar varios problemas: se muestra una vez, con todos sus problemas.
function groupQuotes(quotes: EvidenceQuote[]): (EvidenceQuote & { problems: string[] })[] {
  const byText = new Map<string, EvidenceQuote & { problems: string[] }>();
  for (const q of quotes) {
    const key = `${q.review_id}|${q.text}`;
    const found = byText.get(key);
    if (found) {
      if (!found.problems.includes(q.problem)) found.problems.push(q.problem);
      found.gravity = Math.max(found.gravity, q.gravity);
    } else {
      byText.set(key, { ...q, problems: [q.problem] });
    }
  }
  return [...byText.values()];
}

function EvidenceDrawer({ query, since, maxStars, themeTitle, onClose }: {
  query: EvidenceQuery; since: string | null; maxStars: number; themeTitle: (k: string) => string; onClose: () => void;
}) {
  const [raw, setQuotes] = useState<EvidenceQuote[] | null>(null);
  const quotes = useMemo(() => (raw ? groupQuotes(raw) : null), [raw]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    api.evidence({ lead_ids: query.leads, theme: query.theme, problem: query.problem, since, max_stars: maxStars })
      .then((r) => alive && setQuotes(r.quotes)).catch((e) => alive && setError(errorText(e)));
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => { alive = false; window.removeEventListener("keydown", onKey); };
  }, [query, since, maxStars, onClose]);
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Evidencia: ${query.title}`}>
        <div className="drawer-header">
          <div className="stack" style={{ gap: 4 }}>
            <span className="small muted">{query.subtitle}</span>
            <h2>{capitalize(query.title)}</h2>
            <span className="small muted">Cada cita es el texto exacto de una reseña negativa{quotes ? ` · ${num(quotes.length)} citas` : ""}</span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} aria-label="Cerrar">✕</button>
        </div>
        <div className="drawer-body">
          {error ? <Alert kind="error">{error}</Alert> : quotes == null ? <Spinner label="Cargando citas…" /> : quotes.length === 0 ? (
            <p className="empty">No hay citas con estos filtros.</p>
          ) : quotes.map((q, i) => (
            <div key={`${q.review_id}-${i}`} className="evidence">
              <div>«{q.text}»</div>
              <div className="row wrap" style={{ gap: 8, marginTop: 6 }}>
                <span className="quote-meta">{q.business}</span>
                <Stars n={q.stars} />
                <span className="quote-meta">{date(q.date)}</span>
                {!query.problem && q.problems.map((p) => <span key={p} className="chip">{p}</span>)}
                {!query.theme && !query.problem && q.problems.length === 1 && <span className="chip">{themeTitle(q.theme)}</span>}
                {q.gravity >= 3 && <span className="chip orange">muy grave</span>}
              </div>
            </div>
          ))}
        </div>
      </aside>
    </>
  );
}

// --------------------------------------------------------------------------- filtros

const toggleIn = <T,>(list: T[], v: T) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

function FilterBar({ data, filters, set, sources, onSources }: {
  data: DashboardData; filters: Filters; set: (f: Partial<Filters>) => void;
  sources: PublicSource[]; onSources: (v: PublicSource[]) => void;
}) {
  const dirty = JSON.stringify(filters) !== JSON.stringify(EMPTY_FILTERS);
  return (
    <div className="dash-filters" role="group" aria-label="Filtros">
      <div className="filter-group">
        <span className="filter-label">Rubro</span>
        <div className="row wrap" style={{ gap: 6 }}>
          {data.sectors.map((s) => (
            <button key={s} className={`chip${filters.sectors.includes(s) ? " teal selected" : ""}`} aria-pressed={filters.sectors.includes(s)}
              onClick={() => set({ sectors: toggleIn(filters.sectors, s) })}>{s}</button>
          ))}
        </div>
      </div>
      <div className="filter-group">
        <label className="filter-label" htmlFor="d-period">Período</label>
        <select id="d-period" className="select" value={filters.period} onChange={(e) => set({ period: e.target.value as Filters["period"] })}>
          {PERIODS.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
        </select>
      </div>
      <div className="filter-group">
        <span className="filter-label">Estrellas</span>
        <div className="row" style={{ gap: 6 }}>
          {[1, 2, 3].map((n) => (
            <button key={n} className={`chip${filters.stars.includes(n) ? " teal selected" : ""}`} aria-pressed={filters.stars.includes(n)}
              onClick={() => set({ stars: toggleIn(filters.stars, n) })}>{n}★</button>
          ))}
        </div>
      </div>
      <div className="filter-group">
        <label className="filter-label" htmlFor="d-web">Presencia web</label>
        <select id="d-web" className="select" value={filters.web} onChange={(e) => set({ web: e.target.value as Filters["web"] })}>
          <option value="all">Todos</option>
          <option value="sin">Sin web propia</option>
          <option value="con">Con web propia</option>
        </select>
      </div>
      <div className="filter-group">
        <label className="filter-label" htmlFor="d-grav">Gravedad</label>
        <select id="d-grav" className="select" value={filters.minGravity} onChange={(e) => set({ minGravity: Number(e.target.value) as 1 | 2 | 3 })}>
          <option value={1}>Todas</option>
          <option value={2}>Serias o más</option>
          <option value={3}>Muy graves</option>
        </select>
      </div>
      <div className="filter-group">
        <label className="filter-label" htmlFor="d-theme">Tema</label>
        <select id="d-theme" className="select" value={filters.theme ?? ""} onChange={(e) => set({ theme: e.target.value || null })}>
          <option value="">Todos</option>
          {data.themes.filter((t) => t.key !== "otro").map((t) => <option key={t.key} value={t.key}>{t.title}</option>)}
        </select>
      </div>
      <div className="filter-group public-checks">
        <span className="filter-label">Cruzar con datos públicos</span>
        <div className="row wrap" style={{ gap: 12 }}>
          {PUBLIC_OPTIONS.map((o) => (
            <label key={o.key} className="check small" title={o.hint} style={{ alignItems: "center" }}>
              <input type="checkbox" checked={sources.includes(o.key)} onChange={() => onSources(toggleIn(sources, o.key))} />
              <span>{o.label}</span>
            </label>
          ))}
        </div>
      </div>
      {dirty && <button className="btn btn-ghost btn-sm" onClick={() => set(EMPTY_FILTERS)}>Limpiar filtros</button>}
    </div>
  );
}

const INSIGHT_ICON: Record<Insight["kind"], string> = {
  pain: "●", severe: "▲", solvable: "◆", reputation: "✉", sector: "⇄", trend: "↗", prospects: "★", sample: "!", prices: "$", market: "⌂",
};

// --------------------------------------------------------------------------- datos públicos (tarjetas)

function PublicCard({ c, s }: { c: SectorContext; s: Slice }) {
  const revs = s.reviews.filter((r) => s.byId.get(r.lead)?.sector === c.sector);
  const priceShare = revs.length ? revs.filter((r) => r.problems.some((p) => p.theme === "precios")).length / revs.length : 0;
  const analyzed = s.businesses.filter((b) => b.sector === c.sector).length;
  const where = c.zone ? [c.zone.departamento, c.zone.provincia].filter(Boolean).join(", ") : "sin ubicación";
  const p = c.precios, m = c.mercado;
  return (
    <article className="public-card" aria-label={`Datos públicos: ${c.sector}`}>
      <header>
        <h3>{capitalize(c.sector)}</h3>
        <span className="small faint">{where}{c.rubro ? ` · rubro oficial: ${c.rubro.label}` : ""}</span>
      </header>
      {p && (failed(p) ? <p className="small faint">Precios: {p.error}</p> : (
        <div className="public-block">
          <span className="filter-label">Precios · {p.chapter} · {p.region}</span>
          <div className="public-stats">
            <div><strong>{p.yoy != null ? signedPct(p.yoy) : "—"}</strong><span>el rubro en 12 meses</span></div>
            <div><strong className="muted">{p.yoy_general != null ? signedPct(p.yoy_general) : "—"}</strong><span>inflación general</span></div>
            <div><strong>{pct(priceShare)}</strong><span>de sus quejas son de precios</span></div>
          </div>
          <IndexChart series={p.series} label={p.chapter} baseLabel="Nivel general" />
          <span className="small faint">Índice: 100 = {monthYear(`${p.series[0][0]}-01`)}. Último dato del INDEC: {monthYear(`${p.last_month}-01`)}.</span>
        </div>
      ))}
      {m && (failed(m) ? <p className="small faint">Mercado: {m.error}</p> : (
        <div className="public-block">
          <span className="filter-label">Mercado · {m.department} · {m.year}</span>
          <div className="public-stats">
            <div><strong>{num(m.establishments)}</strong><span>locales con empleados</span></div>
            <div>
              <strong>{m.prev_establishments != null ? `${m.establishments - m.prev_establishments > 0 ? "+" : ""}${num(m.establishments - m.prev_establishments)}` : "—"}</strong>
              <span>contra {m.prev_year ?? "el año anterior"}</span>
            </div>
            <div><strong>{m.employees_per_establishment?.toLocaleString("es-AR") ?? "—"}</strong><span>empleados por local</span></div>
            <div><strong>{num(analyzed)}</strong><span>analizaste</span></div>
          </div>
          <ul className="public-acts small muted">
            {m.activities.map((a) => <li key={a.code}>{a.name} <span className="faint">· {num(a.establishments)}</span></li>)}
          </ul>
          {m.guessed && <span className="small faint">Actividad deducida por el nombre del rubro: tomala como aproximada.</span>}
        </div>
      ))}
    </article>
  );
}

function PublicSection({ context, s }: { context: { data?: ContextResponse; error?: string } | null; s: Slice }) {
  const cards = context?.data?.sectors.filter((c) => s.sectors.includes(c.sector)) ?? [];
  return (
    <section className="card" aria-label="Datos públicos del rubro">
      <div className="card-header">
        <div>
          <h2>Datos públicos del rubro</h2>
          <p>Lo que dicen fuentes oficiales de cada rubro y su zona, para leer las quejas con contexto.</p>
        </div>
      </div>
      {context?.error ? <Alert kind="error">{context.error}</Alert> : !context?.data ? (
        <Spinner label="Consultando INDEC y CEP XXI… la primera vez descarga unos 10 MB." />
      ) : (
        <>
          <div className="public-grid">{cards.map((c) => <PublicCard key={c.sector} c={c} s={s} />)}</div>
          <ul className="public-sources small faint">
            {Object.entries(context.data.sources).map(([k, src]) => (
              <li key={k}><a href={src!.url} target="_blank" rel="noreferrer">{src!.publisher}</a>: {src!.note}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- panel

export function SectorDashboard({ onNew }: { onNew: () => void }) {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [evidence, setEvidence] = useState<EvidenceQuery | null>(null);
  const [sources, setSources] = useState<PublicSource[]>(loadPublic);
  const [context, setContext] = useState<{ key: string; data?: ContextResponse; error?: string } | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const { lists } = useLists();
  const [target, setTarget] = useState<number | null>(null);
  const listId = target ?? pickList(lists);

  useEffect(() => {
    api.dashboard().then(setData).catch((e) => setError(errorText(e)));
  }, []);

  const set = useCallback((f: Partial<Filters>) => setFilters((prev) => ({ ...prev, ...f })), []);
  const close = useCallback(() => setEvidence(null), []);
  const themeTitle = useCallback((k: string) => data?.themes.find((t) => t.key === k)?.title ?? k, [data]);
  const chooseSources = useCallback((v: PublicSource[]) => { setSources(v); savePublic(v); }, []);

  // datos públicos: se piden una vez por rubro (con el centro de todos sus negocios), no en cada filtro
  const contextKey = useMemo(() => (data && sources.length ? JSON.stringify([sources, sectorCenters(data.businesses)]) : ""), [data, sources]);
  useEffect(() => {
    if (!contextKey) return;
    let alive = true;
    const [srcs, sectors] = JSON.parse(contextKey);
    setContext({ key: contextKey });
    api.sectorContext({ sources: srcs, sectors })
      .then((d) => alive && setContext({ key: contextKey, data: d }))
      .catch((e) => alive && setContext({ key: contextKey, error: errorText(e) }));
    return () => { alive = false; };
  }, [contextKey]);
  const ctx = contextKey && context?.key === contextKey ? context : null;

  const s = useMemo(() => (data ? slice(data, filters) : null), [data, filters]);
  const view = useMemo(() => {
    if (!data || !s) return null;
    return {
      k: kpis(s),
      hm: heatmap(s, data.themes),
      problems: topProblems(s, filters.theme),
      tr: trend(s, filters.theme),
      biz: businessStats(s),
      opp: opportunities(s),
      ins: insights(s, data.themes, filters),
      comp: compositions(s),
    };
  }, [data, s, filters]);
  const readings = useMemo(
    () => (view && s ? [...view.ins, ...(ctx?.data ? publicInsights(s, ctx.data.sectors) : [])] : []),
    [view, s, ctx],
  );
  const { sorted: sortedBiz, sort, toggle: sortBy } = useSort(view?.biz ?? NO_ROWS, BIZ_COLUMNS, { key: "solvable", dir: "desc" });

  if (error) return <Alert kind="error">{error}</Alert>;
  if (!data || !s || !view) return <Spinner label="Cargando el panel…" />;
  if (!data.businesses.length) {
    return (
      <div className="card empty">
        <p>Todavía no hay datos: el panel junta todos los análisis del sector que hagas.</p>
        <button className="btn btn-primary" onClick={onNew}>Hacer el primer análisis</button>
      </div>
    );
  }

  const maxStars = filters.stars.length ? Math.max(...filters.stars) : 3;
  const scopeText = `${filters.sectors.length ? filters.sectors.join(", ") : "todos los rubros"}`;
  const openProblem = (theme: string, problem: string, leads: string[]) =>
    setEvidence({ title: problem, subtitle: `${themeTitle(theme)} · ${scopeText}`, leads, theme, problem });
  const accentLabel = filters.theme ? `Con quejas de ${themeTitle(filters.theme).toLowerCase()}` : "Con dolores resolubles";

  // selección para llevar a Mis prospectos (los ya guardados no se marcan)
  const selectable = sortedBiz.filter((b) => !b.business.saved);
  const selected = selectable.filter((b) => checked.has(b.business.id)).map((b) => b.business.id);
  const allChecked = selectable.length > 0 && selectable.every((b) => checked.has(b.business.id));
  const toggleOne = (id: string) => setChecked((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const toggleAll = () => setChecked(allChecked ? new Set() : new Set(selectable.map((b) => b.business.id)));

  async function saveSelected() {
    setSaving(true);
    setSaveMsg(null);
    try {
      const r = await api.saveSectorProspects(selected, listId);
      rememberList(r.list_id ?? listId);
      const where = lists?.find((l) => l.id === (r.list_id ?? listId))?.name;
      const done = new Set(selected.filter((id) => !r.missing.includes(id)));
      setData((d) => d && { ...d, businesses: d.businesses.map((b) => (done.has(b.id) ? { ...b, saved: true } : b)) });
      setChecked(new Set());
      const lost = r.missing.length ? ` ${plural(r.missing.length, "negocio no tiene", "negocios no tienen")} datos de Maps y no se guardó.` : "";
      setSaveMsg({ kind: "info", text: `${plural(r.saved, "negocio guardado", "negocios guardados")} en Mis prospectos${where ? `, en «${where}»` : ""}.${lost}` });
    } catch (e) {
      setSaveMsg({ kind: "error", text: errorText(e) });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="stack dash">
      <FilterBar data={data} filters={filters} set={set} sources={sources} onSources={chooseSources} />

      {!s.reviews.length ? <div className="card empty">Ninguna reseña coincide con estos filtros.</div> : (
        <>
          <div className="stats dash-kpis">
            <div className="stat"><div className="stat-label">Negocios analizados</div><div className="stat-value">{num(view.k.businesses)}</div>
              <div className="stat-hint">{s.sectors.length === 1 ? s.sectors[0] : `${s.sectors.length} rubros`}</div></div>
            <div className="stat"><div className="stat-label">Reseñas negativas leídas</div><div className="stat-value">{num(view.k.reviews)}</div>
              <div className="stat-hint">{pct(view.k.withProblems)} con algún problema concreto</div></div>
            <div className="stat"><div className="stat-label">Dolores resolubles</div><div className="stat-value accent">{pct(view.k.solvable)}</div>
              <div className="stat-hint">atención, turnos, precios o reclamos</div></div>
            <div className="stat"><div className="stat-label">Muy graves</div><div className="stat-value">{pct(view.k.severe)}</div>
              <div className="stat-hint">daño, estafa o riesgo</div></div>
            <div className="stat"><div className="stat-label">Sin respuesta del dueño</div><div className="stat-value">{pct(view.k.unanswered)}</div>
              <div className="stat-hint">de las reseñas negativas</div></div>
          </div>

          {readings.length > 0 && (
            <section className="card insights" aria-label="Lo que dicen los datos">
              <div className="card-header"><div><h2>Lo que dicen los datos</h2><p>Lecturas automáticas sobre el recorte actual: cambian con los filtros.</p></div></div>
              <ul>
                {readings.map((i, n) => (
                  <li key={`${i.kind}-${n}`} className={`insight ${i.kind}`}><span className="insight-icon" aria-hidden>{INSIGHT_ICON[i.kind]}</span>{i.text}</li>
                ))}
              </ul>
            </section>
          )}

          <div className="dash-donuts">
            <ChartCard title="¿Se resuelve con tecnología?" subtitle="Reseñas negativas según sus dolores"
              table={{ head: ["Parte", "Reseñas", "%"], rows: partRows(view.comp.solvable) }}>
              <Donut parts={view.comp.solvable} colors={[VIZ.blue, VIZ.orange, VIZ.muted]} unit="reseñas" />
            </ChartCard>
            <ChartCard title="Presencia web" subtitle="Negocios del recorte"
              table={{ head: ["Parte", "Negocios", "%"], rows: partRows(view.comp.web) }}>
              <Donut parts={view.comp.web} colors={[VIZ.orange, VIZ.aqua, VIZ.blue, VIZ.muted]} unit="negocios" />
            </ChartCard>
            <ChartCard title="Estrellas" subtitle="Clic en una parte para filtrar"
              table={{ head: ["Parte", "Reseñas", "%"], rows: partRows(view.comp.stars) }}>
              <Donut parts={view.comp.stars} colors={[ORDINAL[2], ORDINAL[1], ORDINAL[0]]} unit="reseñas"
                onSelect={(k) => set({ stars: filters.stars.length === 1 && filters.stars[0] === Number(k) ? [] : [Number(k)] })} />
            </ChartCard>
            <ChartCard title="Gravedad" subtitle="La queja más grave de cada reseña"
              table={{ head: ["Parte", "Reseñas", "%"], rows: partRows(view.comp.gravity) }}>
              <Donut parts={view.comp.gravity} colors={ORDINAL} unit="con problemas" />
            </ChartCard>
          </div>

          {sources.length > 0 && <PublicSection context={ctx} s={s} />}

          <div className="dash-grid">
            <ChartCard title="Temas por rubro"
              subtitle="Qué parte de las reseñas negativas de cada rubro menciona cada tema. Clic en una celda para filtrar."
              table={{ head: ["Tema", ...view.hm.sectors], rows: view.hm.rows.map((r) => [r.title, ...r.cells.map((c) => pctCell(c.value))]) }}>
              <Heatmap sectors={view.hm.sectors} rows={view.hm.rows} theme={filters.theme} activeSectors={filters.sectors}
                onCell={(theme, sector) => set({ theme: filters.theme === theme && filters.sectors.length === 1 && filters.sectors[0] === sector ? null : theme, sectors: [sector] })}
                onTheme={(theme) => set({ theme: filters.theme === theme ? null : theme })}
                onSector={(sector) => set({ sectors: filters.sectors.includes(sector) ? filters.sectors.filter((x) => x !== sector) : [...filters.sectors, sector] })} />
            </ChartCard>

            <ChartCard title="Dolores más extendidos"
              subtitle={`Qué porcentaje de los negocios sufre cada problema${filters.theme ? ` (${themeTitle(filters.theme).toLowerCase()})` : ""}. Clic para ver las citas.`}
              table={{ head: ["Problema", "Tema", "Negocios", "% negocios", "Reseñas", "Muy graves"],
                rows: view.problems.map((p) => [p.problem, themeTitle(p.theme), p.businesses, pctCell(p.share), p.reviews, p.severe]) }}>
              <HBars max={1} items={view.problems.map((p) => ({
                key: `${p.theme}|${p.problem}`, label: capitalize(p.problem), sub: themeTitle(p.theme), value: p.share,
                display: `${pct(p.share)} · ${p.businesses}`,
              }))}
                tipFor={(it) => {
                  const p = view.problems.find((x) => `${x.theme}|${x.problem}` === it.key)!;
                  return (<><strong>{pct(p.share)}</strong> de los negocios ({p.businesses} de {s.businesses.length})
                    <div className="small muted">{num(p.reviews)} reseñas · {num(p.severe)} muy graves</div></>);
                }}
                onSelect={(key) => { const p = view.problems.find((x) => `${x.theme}|${x.problem}` === key)!; openProblem(p.theme, p.problem, p.leads); }} />
            </ChartCard>
          </div>

          <ChartCard title="De los dolores a las soluciones"
            subtitle="Lectura sugerida: a qué tipo de solución apunta cada grupo de dolores, cuántos negocios lo sufren y cuántos de ellos no tienen web propia."
            table={{ head: ["Grupo de dolores", "Negocios", "% negocios", "Reseñas", "Sin web propia", "Solución posible"],
              rows: view.opp.map((o) => [o.title, o.businesses, pctCell(o.share), o.reviews, o.noSite, o.solution]) }}>
            <div className="opps">
              {view.opp.map((o) => (
                <div key={o.key} className={`opp${o.solvable ? "" : " muted-opp"}`}>
                  <div className="opp-head">
                    <h3>{o.title}</h3>
                    {!o.solvable && <span className="chip">difícil con tecnología</span>}
                  </div>
                  <div className="opp-bar" aria-hidden><span style={{ width: `${Math.max(2, o.share * 100)}%`, background: o.solvable ? VIZ.blue : VIZ.muted }} /></div>
                  <div className="opp-nums">
                    <span><strong>{pct(o.share)}</strong> de los negocios</span>
                    <span>{num(o.reviews)} reseñas</span>
                    {o.solvable && <span><strong className="text-orange">{num(o.noSite)}</strong> sin web propia</span>}
                  </div>
                  <p className="small muted">{o.solution}</p>
                  {o.top.length > 0 && (
                    <div className="row wrap" style={{ gap: 6 }}>
                      {o.top.map((t) => (
                        <button key={t.problem} className="chip" title="Ver citas"
                          onClick={() => openProblem(t.theme, t.problem, o.leads)}>{t.problem} · {t.reviews}</button>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </ChartCard>

          <div className="dash-grid">
            <ChartCard title="Evolución"
              subtitle={`Reseñas negativas por ${view.tr.unit} y cuántas ${filters.theme ? `hablan de ${themeTitle(filters.theme).toLowerCase()}` : "tienen dolores resolubles"}${view.tr.capped ? " (últimos 2 años con datos)" : ""}.`}
              table={{ head: [capitalize(view.tr.unit), "Reseñas negativas", accentLabel],
                rows: view.tr.buckets.map((b) => [b.partial ? `${b.key} (en curso)` : b.key, b.total, b.hits]) }}>
              <TrendChart buckets={view.tr.buckets} accentLabel={accentLabel} asOf={view.tr.asOf} />
            </ChartCard>

            <ChartCard title="Negocios: quejas y dolores resolubles"
              subtitle="Cada punto es un negocio. Arriba a la derecha: mucha queja y dolores que se pueden resolver. Clic para ver sus citas."
              table={{ head: ["Negocio", "Rubro", "% quejas", "% resolubles", "Web"],
                rows: view.biz.map((b) => [b.business.name, b.business.sector, pctCell(b.business.negative_ratio ?? 0), pctCell(b.solvable),
                  b.business.website_type ? WEB[b.business.website_type].label : "sin dato"]) }}>
              <Scatter xLabel="% de quejas en Google (reseñas de 1 y 2★)" yLabel="% de sus reseñas negativas con dolores resolubles"
                legend={[{ color: VIZ.orange, label: "Sin web propia" }, { color: VIZ.blue, label: "Con web propia" }, { color: VIZ.muted, label: "Sin dato" }]}
                points={view.biz.filter((b) => b.business.negative_ratio != null).map((b) => {
                  const site = ownSite(b.business);
                  return {
                    id: b.business.id, x: b.business.negative_ratio ?? 0, y: b.solvable,
                    color: site == null ? VIZ.muted : site ? VIZ.blue : VIZ.orange, label: b.business.name,
                    detail: (<><strong>{b.business.name}</strong>
                      <div className="small muted">{b.business.sector} · {b.business.website_type ? WEB[b.business.website_type].label : "web sin dato"}</div>
                      <div className="small">{pct(b.business.negative_ratio ?? 0)} de quejas · {pct(b.solvable)} resolubles</div>
                      {b.topProblem && <div className="small faint">Dolor principal: {b.topProblem}</div>}</>),
                  };
                })}
                onSelect={(id) => {
                  const b = s.byId.get(id)!;
                  setEvidence({ title: b.name, subtitle: `${b.sector} · todas sus quejas`, leads: [id], theme: filters.theme });
                }} />
            </ChartCard>
          </div>

          <section className="card" aria-label="Negocios">
            <div className="card-header">
              <div>
                <h2>Negocios</h2>
                <p>Los negocios del recorte con sus dolores. Marcá los que quieras trabajar y guardalos en Mis prospectos; tocá un negocio para ver sus citas.</p>
              </div>
              <div className="row" style={{ gap: 8 }}>
              {lists && lists.length > 0 && (
                <ListPicker id="sector-list" label="Lista donde guardar" lists={lists} value={listId} onChange={setTarget} />
              )}
              <button className="btn btn-primary btn-sm" disabled={!selected.length || saving} onClick={saveSelected}>
                {saving ? "Guardando…" : `Guardar en Mis prospectos${selected.length ? ` (${selected.length})` : ""}`}
              </button>
              </div>
            </div>
            {saveMsg && (
              <Alert kind={saveMsg.kind}>
                {saveMsg.text} {saveMsg.kind === "info" && <a href="#/prospectos">Ver Mis prospectos</a>}
              </Alert>
            )}
            <div className="table-wrap">
              <table>
                <SortableHead columns={BIZ_COLUMNS} sort={sort} onSort={sortBy}
                  before={<th><input type="checkbox" checked={allChecked} disabled={!selectable.length} onChange={toggleAll} aria-label="Marcar todos los del recorte" /></th>}
                  after={<th />} />
                <tbody>
                  {sortedBiz.map((b) => (
                    <tr key={b.business.id} className="clickable"
                      onClick={() => setEvidence({ title: b.business.name, subtitle: `${b.business.sector} · todas sus quejas`, leads: [b.business.id], theme: filters.theme })}>
                      <td onClick={(e) => e.stopPropagation()}>
                        <input type="checkbox" checked={b.business.saved || checked.has(b.business.id)} disabled={b.business.saved}
                          onChange={() => toggleOne(b.business.id)} aria-label={`Marcar ${b.business.name}`} />
                      </td>
                      <td>
                        <div className="lead-name">{b.business.name}{b.business.saved && <span className="chip teal" style={{ marginLeft: 6 }}>✓ En prospectos</span>}</div>
                        <div className="small faint">{b.business.sector}{b.business.phone ? ` · ${b.business.phone}` : ""}</div>
                      </td>
                      <td>{b.business.website_type ? <span className={`chip ${WEB[b.business.website_type].chip}`}>{WEB[b.business.website_type].label}</span> : <span className="faint">sin dato</span>}</td>
                      <td className="right num">{b.business.rating != null ? `★ ${b.business.rating.toLocaleString("es-AR")}` : "—"}</td>
                      <td className="right num">{b.business.negative_ratio != null ? pct(b.business.negative_ratio) : "—"}</td>
                      <td className="right num">{num(b.reviews)}</td>
                      <td className="right num"><strong>{pct(b.solvable)}</strong></td>
                      <td className="muted">{b.topProblem ?? "—"}</td>
                      <td>{b.business.maps_url && <a href={b.business.maps_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>Maps</a>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      {evidence && <EvidenceDrawer query={evidence} since={s.since} maxStars={maxStars} themeTitle={themeTitle} onClose={close} />}
      <p className="small faint" style={{ margin: 0 }}>
        Las soluciones son una lectura sugerida para pensar la propuesta: {FAMILIES.filter((f) => f.solvable).map((f) => f.title.toLowerCase()).join(", ")} se pueden atacar con herramientas digitales; el trato y la calidad del servicio, mucho menos.
      </p>
    </div>
  );
}
