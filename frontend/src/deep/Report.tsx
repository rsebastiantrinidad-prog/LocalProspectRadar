import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type DeepReport, type DeepRun, type Quote, type ReportBusiness, type ReportProblem, type Scope } from "../api";
import { SortableHead, useSort, type Column } from "../components/sortable";
import { Alert, Bar, Card, Spinner, Stat } from "../components/ui";
import { capitalize, date, dateTime, monthYear, num, pct, plural, usd } from "../format";
import { Gravity, gravityLabel, SCOPE_ORDER, SCOPES, ScopeChip, Stars } from "./labels";

type Sort = "breadth" | "frequency" | "gravity";

const SORTS: Record<Sort, { label: string; compare: (a: ReportProblem, b: ReportProblem) => number }> = {
  breadth: { label: "Más negocios afectados", compare: (a, b) => b.businesses - a.businesses || b.reviews - a.reviews },
  frequency: { label: "Más reseñas", compare: (a, b) => b.reviews - a.reviews || b.businesses - a.businesses },
  gravity: { label: "Más graves", compare: (a, b) => b.gravity_avg - a.gravity_avg || b.severe - a.severe },
};

function QuoteMeta({ quote }: { quote: Quote }) {
  return (
    <div className="quote-meta row wrap" style={{ gap: 8 }}>
      <span>{quote.business}</span>
      <Stars n={quote.stars} />
      <span>{date(quote.date)}</span>
    </div>
  );
}

function ProblemCard({ problem, totalBusinesses, onOpen }: { problem: ReportProblem; totalBusinesses: number; onOpen: () => void }) {
  const quote = problem.quotes[0];
  return (
    <article className="problem">
      <div>
        <div className="row wrap">
          <h3 className="problem-title">{capitalize(problem.problem)}</h3>
          <span className="chip">{problem.theme_title}</span>
          <ScopeChip scope={problem.scope} />
        </div>
        {quote && (
          <blockquote className="quote">
            «{quote.text}»
            <QuoteMeta quote={quote} />
          </blockquote>
        )}
        {problem.variants.length > 0 && <div className="variants">También dicho como: {problem.variants.join(" · ")}</div>}
      </div>
      <div className="problem-meta">
        <div className="meter">
          <span className="muted">Negocios</span>
          <strong className="num">{problem.businesses} de {totalBusinesses}</strong>
          <Bar value={problem.share_businesses} />
        </div>
        <div className="meter">
          <span className="muted">Reseñas</span>
          <strong className="num">{num(problem.reviews)} ({pct(problem.share_reviews)})</strong>
          <Bar value={problem.share_reviews} />
        </div>
        <div className="row wrap" style={{ gap: 8 }}>
          <span className="muted">Gravedad</span>
          <Gravity value={problem.gravity_avg} />
          <span>{gravityLabel(problem.gravity_avg)}</span>
          {problem.severe > 0 && <span className="chip orange">{plural(problem.severe, "muy grave", "muy graves")}</span>}
        </div>
        <div className="small muted">
          {num(problem.recent)} en el último año{problem.last_seen ? ` · última ${date(problem.last_seen)}` : ""}
        </div>
        {problem.scope === "concentrado" && (
          <div className="small faint">{pct(problem.top_business.share)} de las reseñas son de {problem.top_business.name}</div>
        )}
        <button className="btn btn-secondary btn-sm" onClick={onOpen}>Ver evidencia ({num(problem.reviews)})</button>
      </div>
    </article>
  );
}

function EvidenceDrawer({ runId, problem, onClose }: { runId: number; problem: ReportProblem; onClose: () => void }) {
  const [quotes, setQuotes] = useState<Quote[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api.problem(runId, problem.theme, problem.problem)
      .then((r) => alive && setQuotes(r.quotes))
      .catch((e: Error) => alive && setError(e.message));
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      alive = false;
      window.removeEventListener("keydown", onKey);
    };
  }, [runId, problem, onClose]);

  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Evidencia: ${problem.problem}`}>
        <div className="drawer-header">
          <div className="stack" style={{ gap: 4 }}>
            <span className="small muted">{problem.theme_title}</span>
            <h2>{capitalize(problem.problem)}</h2>
            <span className="small muted">
              {plural(problem.reviews, "reseña", "reseñas")} de {plural(problem.businesses, "negocio", "negocios")} · cada cita es el texto exacto de la reseña
            </span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} aria-label="Cerrar">✕</button>
        </div>
        <div className="drawer-body">
          {error ? <Alert kind="error">{error}</Alert> : quotes == null ? <Spinner label="Cargando citas…" /> : quotes.map((q, i) => (
            <div key={`${q.review_id}-${i}`} className="evidence">
              <div>«{q.text}»</div>
              <div className="row wrap" style={{ gap: 8, marginTop: 6 }}>
                <QuoteMeta quote={q} />
                {q.label && q.label !== problem.problem && <span className="chip">{q.label}</span>}
                {q.gravity >= 3 && <span className="chip orange">muy grave</span>}
              </div>
            </div>
          ))}
        </div>
      </aside>
    </>
  );
}

function exportJson(run: DeepRun, report: DeepReport) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `analisis_${report.sector.replace(/\s+/g, "_")}_${run.id}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

const BUSINESS_COLUMNS: Column<ReportBusiness>[] = [
  { key: "name", label: "Negocio", value: (b) => b.name },
  { key: "reviews", label: "Reseñas leídas", value: (b) => b.reviews, align: "right", firstDir: "desc" },
  { key: "with", label: "Con problemas", value: (b) => b.share_with_problems, align: "right", firstDir: "desc" },
  { key: "complaints", label: "% de quejas", value: (b) => b.negative_ratio, align: "right", firstDir: "desc", title: "Reseñas de 1 y 2★ sobre el total, según el histograma de Google" },
  { key: "problems", label: "Problemas principales", value: (b) => b.top_problems.join(" · ") },
];

export function Report({ run, report }: { run: DeepRun; report: DeepReport }) {
  const [theme, setTheme] = useState<string | null>(null);
  const [scope, setScope] = useState<Scope | "all">("all");
  const [sort, setSort] = useState<Sort>("breadth");
  const [open, setOpen] = useState<ReportProblem | null>(null);
  const close = useCallback(() => setOpen(null), []);
  const c = report.coverage;
  const { sorted: businesses, sort: bizSort, toggle: sortBusinesses } = useSort(report.businesses, BUSINESS_COLUMNS, { key: "reviews", dir: "desc" });

  const inTheme = useMemo(() => report.problems.filter((p) => !theme || p.theme === theme), [report, theme]);
  const shown = useMemo(
    () => inTheme.filter((p) => scope === "all" || p.scope === scope).sort(SORTS[sort].compare),
    [inTheme, scope, sort],
  );
  const scopeCount = (s: Scope) => inTheme.filter((p) => p.scope === s).length;
  const themeTitle = report.themes.find((t) => t.theme === theme)?.title;

  return (
    <>
      <Card
        title={`Problemas del sector · ${capitalize(report.sector)}`}
        subtitle={`Análisis #${run.id} · ${dateTime(report.generated_at)} · ${usd(run.cost_usd)} en Apify${report.run.model ? ` · ${report.run.model.replace("openai/", "")}` : ""}`}
        actions={<button className="btn btn-ghost btn-sm" onClick={() => exportJson(run, report)}>Exportar JSON</button>}
      >
        <div className="stats report-stats">
          <Stat label="Negocios analizados" value={num(c.businesses)} />
          <Stat label="Reseñas negativas leídas" value={num(c.reviews)} hint={`${pct(c.reviews ? c.reviews_with_problems / c.reviews : null)} con algún problema concreto`} />
          <Stat label="Problemas que se repiten" value={num(report.problems.length)} hint={`más ${num(Math.max(0, c.groups - report.problems.length))} casos sueltos`} />
          <Stat label="Período de las reseñas" value={<span style={{ fontSize: 16, whiteSpace: "nowrap" }}>{monthYear(c.from)} – {monthYear(c.to)}</span>} hint={`${num(c.recent_reviews)} del último año`} />
        </div>
        {report.discovery && (
          <p className="small muted" style={{ margin: "12px 0 0" }}>
            Se relevaron {plural(report.discovery.found, "negocio", "negocios")} en Maps y se analizaron los {num(report.discovery.analyzed)} con más reseñas negativas
            {report.discovery.left_out_for_budget > 0 ? `; ${num(report.discovery.left_out_for_budget)} quedaron afuera por el gasto máximo` : ""}.
          </p>
        )}
      </Card>

      <Card title="Temas" subtitle="Qué parte de las reseñas negativas menciona cada tema. Hacé clic en uno para filtrar los problemas.">
        {report.themes.length === 0 ? <p className="empty">No se detectaron problemas.</p> : (
          <div className="theme-bars">
            {report.themes.map((t) => (
              <button key={t.theme} className={`theme-bar${theme === t.theme ? " selected" : ""}`} aria-pressed={theme === t.theme}
                onClick={() => setTheme(theme === t.theme ? null : t.theme)}>
                <span>{t.title}</span>
                <Bar value={t.share_reviews} />
                <span className="small muted num">
                  {pct(t.share_reviews)} · {plural(t.businesses, "negocio", "negocios")}
                  {t.severe_share ? <span className="faint"> · {pct(t.severe_share)} graves</span> : null}
                </span>
              </button>
            ))}
          </div>
        )}
      </Card>

      <Card title="Problemas" subtitle="Un problema del sector se repite en muchos negocios; uno concentrado viene casi todo de un negocio. Los porcentajes son sobre las reseñas negativas leídas.">
        <div className="filters">
          <button className={`chip${scope === "all" ? " selected" : ""}`} onClick={() => setScope("all")}>Todos · {inTheme.length}</button>
          {SCOPE_ORDER.map((s) => (
            <button key={s} className={`chip ${SCOPES[s].color}${scope === s ? " selected" : ""}`} title={SCOPES[s].help}
              onClick={() => setScope(scope === s ? "all" : s)}>
              {SCOPES[s].label} · {scopeCount(s)}
            </button>
          ))}
          {themeTitle && (
            <button className="chip teal selected" onClick={() => setTheme(null)} aria-label={`Quitar filtro ${themeTitle}`}>{themeTitle} ✕</button>
          )}
          <span className="spacer" />
          <span className="row nowrap">
            <label className="small muted" htmlFor="sort">Ordenar por</label>
            <select id="sort" className="select" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
              {(Object.keys(SORTS) as Sort[]).map((k) => <option key={k} value={k}>{SORTS[k].label}</option>)}
            </select>
          </span>
        </div>
        {shown.length === 0 ? <p className="empty">Ningún problema con estos filtros.</p> : shown.map((p) => (
          <ProblemCard key={`${p.theme}:${p.problem}`} problem={p} totalBusinesses={c.businesses} onOpen={() => setOpen(p)} />
        ))}
      </Card>

      <Card title="Negocios" subtitle="Cuánto aporta cada negocio al análisis y sus problemas principales.">
        <div className="table-wrap">
          <table>
            <SortableHead columns={BUSINESS_COLUMNS} sort={bizSort} onSort={sortBusinesses} />
            <tbody>
              {businesses.map((b) => (
                <tr key={b.lead_id}>
                  <td>{b.name}</td>
                  <td className="right num">{num(b.reviews)}</td>
                  <td className="right num">{pct(b.share_with_problems)}</td>
                  <td className="right num">{pct(b.negative_ratio)}</td>
                  <td className="muted">{b.top_problems.join(" · ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {open && <EvidenceDrawer runId={run.id} problem={open} onClose={close} />}
    </>
  );
}
