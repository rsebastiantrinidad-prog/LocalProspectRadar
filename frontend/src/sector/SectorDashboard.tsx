import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type DashboardData, type EvidenceQuote } from "../api";
import { SortableHead, useSort, type Column } from "../components/sortable";
import { Alert, Spinner } from "../components/ui";
import { capitalize, date, num } from "../format";
import { Stars } from "../deep/labels";
import { WEB } from "../search/web";
import { ChartCard, Heatmap, HBars, Scatter, TrendChart, VIZ } from "./charts";
import {
  businessStats, EMPTY_FILTERS, FAMILIES, heatmap, insights, kpis, opportunities, ownSite, PERIODS, slice, topProblems, trend,
  type BusinessStat, type Filters, type Insight,
} from "./data";
import { WEB_ORDER } from "../search/web";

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
const pctCell = (x: number) => ({ display: pct(x), value: x });

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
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

function FilterBar({ data, filters, set }: { data: DashboardData; filters: Filters; set: (f: Partial<Filters>) => void }) {
  const toggle = <T,>(list: T[], v: T) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const dirty = JSON.stringify(filters) !== JSON.stringify(EMPTY_FILTERS);
  return (
    <div className="dash-filters" role="group" aria-label="Filtros">
      <div className="filter-group">
        <span className="filter-label">Rubro</span>
        <div className="row wrap" style={{ gap: 6 }}>
          {data.sectors.map((s) => (
            <button key={s} className={`chip${filters.sectors.includes(s) ? " teal selected" : ""}`} aria-pressed={filters.sectors.includes(s)}
              onClick={() => set({ sectors: toggle(filters.sectors, s) })}>{s}</button>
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
              onClick={() => set({ stars: toggle(filters.stars, n) })}>{n}★</button>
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
      {dirty && <button className="btn btn-ghost btn-sm" onClick={() => set(EMPTY_FILTERS)}>Limpiar filtros</button>}
    </div>
  );
}

const INSIGHT_ICON: Record<Insight["kind"], string> = {
  pain: "●", severe: "▲", solvable: "◆", reputation: "✉", sector: "⇄", trend: "↗", prospects: "★", sample: "!",
};

// --------------------------------------------------------------------------- panel

export function SectorDashboard({ onNew }: { onNew: () => void }) {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [evidence, setEvidence] = useState<EvidenceQuery | null>(null);

  useEffect(() => {
    api.dashboard().then(setData).catch((e) => setError(errorText(e)));
  }, []);

  const set = useCallback((f: Partial<Filters>) => setFilters((prev) => ({ ...prev, ...f })), []);
  const close = useCallback(() => setEvidence(null), []);
  const themeTitle = useCallback((k: string) => data?.themes.find((t) => t.key === k)?.title ?? k, [data]);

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
    };
  }, [data, s, filters]);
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


  return (
    <div className="stack dash">
      <FilterBar data={data} filters={filters} set={set} />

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

          {view.ins.length > 0 && (
            <section className="card insights" aria-label="Lo que dicen los datos">
              <div className="card-header"><div><h2>Lo que dicen los datos</h2><p>Lecturas automáticas sobre el recorte actual: cambian con los filtros.</p></div></div>
              <ul>
                {view.ins.map((i) => (
                  <li key={i.kind} className={`insight ${i.kind}`}><span className="insight-icon" aria-hidden>{INSIGHT_ICON[i.kind]}</span>{i.text}</li>
                ))}
              </ul>
            </section>
          )}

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
              table={{ head: [capitalize(view.tr.unit), "Reseñas negativas", accentLabel], rows: view.tr.buckets.map((b) => [b.key, b.total, b.hits]) }}>
              <TrendChart buckets={view.tr.buckets} accentLabel={accentLabel} />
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
              <div><h2>Negocios</h2><p>Los negocios del recorte con sus dolores. Tocá un encabezado para ordenar y un negocio para ver sus citas.</p></div>
            </div>
            <div className="table-wrap">
              <table>
                <SortableHead columns={BIZ_COLUMNS} sort={sort} onSort={sortBy} after={<th />} />
                <tbody>
                  {sortedBiz.map((b) => (
                    <tr key={b.business.id} className="clickable"
                      onClick={() => setEvidence({ title: b.business.name, subtitle: `${b.business.sector} · todas sus quejas`, leads: [b.business.id], theme: filters.theme })}>
                      <td><div className="lead-name">{b.business.name}</div><div className="small faint">{b.business.sector}{b.business.phone ? ` · ${b.business.phone}` : ""}</div></td>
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
