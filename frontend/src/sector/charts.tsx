// Gráficos del panel, hechos a mano en HTML/SVG (sin librerías). Siguen la guía de visualización:
// colores validados contra la superficie oscura, marcas finas, grilla tenue, tooltip en cada marca y
// una vista en tabla para cada gráfico (el tooltip nunca es la única forma de leer un valor).

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { SortableHead, useSort, type Column } from "../components/sortable";
import { num } from "../format";

// Paleta categórica (validada en modo oscuro sobre #111a2e): azul y naranja. Gris = contexto.
export const VIZ = { blue: "#3987e5", orange: "#d95926", muted: "#5f6e8a", grid: "#24314d" };

// Escala secuencial de un solo tono (azul), de "casi nada" (cerca del fondo) a "mucho" (claro).
const RAMP = ["#16223b", "#104281", "#184f95", "#1c5cab", "#256abf", "#3987e5", "#5598e7", "#86b6ef"];
const RAMP_STOPS = [0.0001, 0.05, 0.1, 0.2, 0.3, 0.45, 0.6]; // límites de cada escalón (share 0 a 1)

export function rampColor(value: number): { fill: string; ink: string } {
  let i = 0;
  while (i < RAMP_STOPS.length && value >= RAMP_STOPS[i]) i++;
  return { fill: RAMP[i], ink: i >= 5 ? "#0a1020" : "#e8edf5" };
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

// Ancho disponible del contenedor (los gráficos SVG se dibujan en píxeles reales, sin estirar el texto).
function useWidth(): [(el: HTMLDivElement | null) => void, number] {
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.round(entry.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [el]);
  return [setEl, width];
}

// --------------------------------------------------------------------------- tarjeta y tooltip

// Celda de la vista en tabla: texto, número, o un valor mostrado de una forma y ordenado por otra ("71%" / 0.71).
export type Cell = string | number | { display: string; value: number };
type Row = Cell[];

const cellValue = (c: Cell) => (typeof c === "object" ? c.value : c);
const cellText = (c: Cell) => (typeof c === "object" ? c.display : typeof c === "number" ? num(c) : c);

function ChartTable({ head, rows }: { head: string[]; rows: Row[] }) {
  const columns = useMemo<Column<Row>[]>(() => head.map((h, i) => {
    const numeric = rows.some((r) => typeof r[i] !== "string");
    return { key: String(i), label: h, value: (r: Row) => cellValue(r[i]), align: numeric ? "right" : undefined, firstDir: numeric ? "desc" : "asc" };
  }), [head, rows]);
  const { sorted, sort, toggle } = useSort(rows, columns, { key: "", dir: "asc" }); // sin orden: como viene del gráfico
  return (
    <div className="table-wrap viz-table">
      <table>
        <SortableHead columns={columns} sort={sort} onSort={toggle} />
        <tbody>
          {sorted.map((r, i) => (
            <tr key={i}>{r.map((c, j) => <td key={j} className={typeof c === "string" ? "" : "right num"}>{cellText(c)}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ChartCard({ title, subtitle, table, actions, children }: {
  title: string;
  subtitle?: ReactNode;
  table: { head: string[]; rows: Row[] };
  actions?: ReactNode;
  children: ReactNode;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="card viz-card" aria-label={title}>
      <div className="card-header">
        <div>
          <h2>{title}</h2>
          {subtitle && <p>{subtitle}</p>}
        </div>
        <div className="row">
          {actions}
          <button className="btn btn-ghost btn-sm" onClick={() => setAsTable(!asTable)} aria-pressed={asTable}>
            {asTable ? "Ver gráfico" : "Ver tabla"}
          </button>
        </div>
      </div>
      {asTable ? <ChartTable head={table.head} rows={table.rows} /> : children}
    </section>
  );
}

interface Tip { x: number; y: number; content: ReactNode }

function useTip() {
  const [tip, setTip] = useState<Tip | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const show = (e: { clientX: number; clientY: number }, content: ReactNode) => {
    const r = box.current?.getBoundingClientRect();
    if (r) setTip({ x: e.clientX - r.left, y: e.clientY - r.top, content });
  };
  const node = tip && (
    <div className="viz-tip" role="tooltip" style={{ left: tip.x, top: tip.y }}>{tip.content}</div>
  );
  return { box, show, hide: () => setTip(null), node };
}

// --------------------------------------------------------------------------- barras horizontales

export interface BarItem { key: string; label: string; sub?: string; value: number; display: string; selected?: boolean }

export function HBars({ items, max, onSelect, color = VIZ.blue, tipFor }: {
  items: BarItem[];
  max?: number;
  onSelect?: (key: string) => void;
  color?: string;
  tipFor?: (item: BarItem) => ReactNode;
}) {
  const { box, show, hide, node } = useTip();
  const top = max ?? Math.max(...items.map((i) => i.value), 0.0001);
  if (!items.length) return <p className="empty">Sin datos con estos filtros.</p>;
  return (
    <div className="hbars" ref={box} onPointerLeave={hide}>
      {items.map((it) => (
        <button key={it.key} className={`hbar${it.selected ? " selected" : ""}`} onClick={() => onSelect?.(it.key)}
          onPointerMove={(e) => tipFor && show(e, tipFor(it))} onFocus={(e) => {
            const r = (e.target as HTMLElement).getBoundingClientRect();
            tipFor && show({ clientX: r.left + 40, clientY: r.top }, tipFor(it));
          }} onBlur={hide}>
          <span className="hbar-label">
            <span>{it.label}</span>
            {it.sub && <span className="small faint">{it.sub}</span>}
          </span>
          <span className="hbar-track">
            <span className="hbar-fill" style={{ width: `${Math.max(1.5, (it.value / top) * 100)}%`, background: color }} />
          </span>
          <span className="hbar-value num">{it.display}</span>
        </button>
      ))}
      {node}
    </div>
  );
}

// --------------------------------------------------------------------------- mapa de calor

export interface HeatRow { theme: string; title: string; cells: { sector: string; value: number; hits: number; total: number }[] }

export function Heatmap({ sectors, rows, theme, activeSectors, onCell, onTheme, onSector }: {
  sectors: string[];
  rows: HeatRow[];
  theme: string | null;
  activeSectors: string[];
  onCell: (theme: string, sector: string) => void;
  onTheme: (theme: string) => void;
  onSector: (sector: string) => void;
}) {
  const { box, show, hide, node } = useTip();
  if (!sectors.length) return <p className="empty">Sin datos con estos filtros.</p>;
  const cols = `minmax(150px, 1.2fr) repeat(${sectors.length}, minmax(64px, 1fr))`;
  return (
    <div className="heatmap" ref={box} onPointerLeave={hide}>
      <div className="heat-row heat-head" style={{ gridTemplateColumns: cols }}>
        <span />
        {sectors.map((s) => (
          <button key={s} className={`heat-col${activeSectors.includes(s) ? " active" : ""}`} onClick={() => onSector(s)} title={`Filtrar por ${s}`}>{s}</button>
        ))}
      </div>
      {rows.map((row) => (
        <div key={row.theme} className={`heat-row${theme === row.theme ? " active" : ""}`} style={{ gridTemplateColumns: cols }}>
          <button className="heat-theme" onClick={() => onTheme(row.theme)} title={`Filtrar por ${row.title}`}>{row.title}</button>
          {row.cells.map((c) => {
            const { fill, ink } = rampColor(c.value);
            const tip = (
              <>
                <strong>{pct(c.value)}</strong> de las reseñas negativas
                <div className="small muted">{row.title} · {c.sector}</div>
                <div className="small faint">{num(c.hits)} de {num(c.total)} reseñas</div>
              </>
            );
            return (
              <button key={c.sector} className="heat-cell" style={{ background: fill, color: ink }}
                aria-label={`${row.title} en ${c.sector}: ${pct(c.value)}`}
                onClick={() => onCell(row.theme, c.sector)} onPointerMove={(e) => show(e, tip)}
                onFocus={(e) => { const r = e.currentTarget.getBoundingClientRect(); show({ clientX: r.left + r.width / 2, clientY: r.top }, tip); }}
                onBlur={hide}>
                {c.total ? pct(c.value) : "—"}
              </button>
            );
          })}
        </div>
      ))}
      <div className="heat-scale" aria-label="Escala">
        <span className="small faint">0%</span>
        {RAMP.slice(1).map((c) => <i key={c} style={{ background: c }} />)}
        <span className="small faint">60%+ de las reseñas negativas</span>
      </div>
      {node}
    </div>
  );
}

// --------------------------------------------------------------------------- evolución (línea)

export function TrendChart({ buckets, accentLabel }: { buckets: { key: string; total: number; hits: number }[]; accentLabel: string }) {
  const [ref, width] = useWidth();
  const { box, show, hide, node } = useTip();
  const [hover, setHover] = useState<number | null>(null);
  if (!buckets.length) return <p className="empty">Sin fechas con estos filtros.</p>;
  const h = 230, pad = { l: 36, r: 124, t: 12, b: 26 };
  const w = width;
  const max = Math.max(1, ...buckets.map((b) => b.total));
  const step = max <= 5 ? 1 : max <= 10 ? 2 : max <= 25 ? 5 : max <= 50 ? 10 : Math.ceil(max / 5 / 10) * 10;
  const top = Math.ceil(max / step) * step;
  const x = (i: number) => pad.l + (buckets.length === 1 ? (w - pad.l - pad.r) / 2 : (i / (buckets.length - 1)) * (w - pad.l - pad.r));
  const y = (v: number) => pad.t + (1 - v / top) * (h - pad.t - pad.b);
  const path = (key: "total" | "hits") => buckets.map((b, i) => `${i ? "L" : "M"}${x(i)},${y(b[key])}`).join(" ");
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const labelEvery = Math.max(1, Math.ceil(buckets.length / Math.floor((w - pad.l - pad.r) / 70)));
  const last = buckets.length - 1;

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
    const px = e.clientX - r.left;
    const i = Math.max(0, Math.min(last, Math.round(((px - pad.l) / (w - pad.l - pad.r)) * last)));
    setHover(i);
    const b = buckets[i];
    show(e, (
      <>
        <div className="small muted">{b.key}</div>
        <div><i className="tip-key" style={{ background: VIZ.blue }} /><strong>{num(b.hits)}</strong> {accentLabel}</div>
        <div><i className="tip-key" style={{ background: VIZ.muted }} /><strong>{num(b.total)}</strong> reseñas negativas</div>
      </>
    ));
  };

  return (
    <div ref={ref}>
      <div ref={box} className="viz-svg-wrap" onPointerLeave={() => { hide(); setHover(null); }}>
        <svg width={w} height={h} role="img" aria-label={`Evolución: ${accentLabel} y total de reseñas negativas`}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={w - pad.r} y1={y(t)} y2={y(t)} stroke={VIZ.grid} strokeWidth={1} />
              <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" className="viz-axis">{num(t)}</text>
            </g>
          ))}
          {buckets.map((b, i) => (i % labelEvery === 0 || i === last) && (
            <text key={b.key} x={x(i)} y={h - 6} textAnchor="middle" className="viz-axis">{b.key}</text>
          ))}
          <path d={path("total")} fill="none" stroke={VIZ.muted} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          <path d={path("hits")} fill="none" stroke={VIZ.blue} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {hover != null && <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={h - pad.b} stroke="#93a1b8" strokeWidth={1} />}
          {hover != null && <circle cx={x(hover)} cy={y(buckets[hover].hits)} r={4.5} fill={VIZ.blue} stroke="#111a2e" strokeWidth={2} />}
          {/* etiquetas directas al final de cada línea */}
          <text x={x(last) + 8} y={y(buckets[last].total) + 4} className="viz-label">Total negativas</text>
          <text x={x(last) + 8} y={y(buckets[last].hits) + (Math.abs(y(buckets[last].hits) - y(buckets[last].total)) < 14 ? 16 : 4)} className="viz-label">{accentLabel.length > 18 ? `${accentLabel.slice(0, 17)}…` : accentLabel}</text>
          <rect x={pad.l} y={pad.t} width={w - pad.l - pad.r} height={h - pad.t - pad.b} fill="transparent" onPointerMove={onMove} />
        </svg>
        {node}
      </div>
      <div className="viz-legend">
        <span><i style={{ background: VIZ.blue }} />{accentLabel}</span>
        <span><i style={{ background: VIZ.muted }} />Total de reseñas negativas</span>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------- dispersión

export interface Point { id: string; x: number; y: number; color: string; label: string; detail: ReactNode }

export function Scatter({ points, xLabel, yLabel, legend, onSelect }: {
  points: Point[];
  xLabel: string;
  yLabel: string;
  legend: { color: string; label: string }[];
  onSelect?: (id: string) => void;
}) {
  const [ref, width] = useWidth();
  const { box, show, hide, node } = useTip();
  if (!points.length) return <p className="empty">Sin negocios con estos filtros.</p>;
  const h = 300, pad = { l: 44, r: 16, t: 14, b: 40 };
  const w = width;
  const maxX = Math.min(1, Math.max(0.1, Math.ceil(Math.max(...points.map((p) => p.x)) * 10) / 10));
  const x = (v: number) => pad.l + (v / maxX) * (w - pad.l - pad.r);
  const y = (v: number) => pad.t + (1 - v) * (h - pad.t - pad.b);
  const xTicks = Array.from({ length: Math.round(maxX * 10) + 1 }, (_, i) => i / 10).filter((_, i, a) => a.length <= 6 || i % 2 === 0);
  return (
    <div ref={ref}>
      <div ref={box} className="viz-svg-wrap" onPointerLeave={hide}>
        <svg width={w} height={h} role="img" aria-label={`${yLabel} según ${xLabel}`}>
          {[0, 0.25, 0.5, 0.75, 1].map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={w - pad.r} y1={y(t)} y2={y(t)} stroke={VIZ.grid} strokeWidth={1} />
              <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" className="viz-axis">{pct(t)}</text>
            </g>
          ))}
          {xTicks.map((t) => <text key={t} x={x(t)} y={h - pad.b + 16} textAnchor="middle" className="viz-axis">{pct(t)}</text>)}
          <text x={(w + pad.l - pad.r) / 2} y={h - 4} textAnchor="middle" className="viz-axis">{xLabel}</text>
          <text x={pad.l + 6} y={pad.t + 12} className="viz-quadrant">Arriba a la derecha: muchas quejas y dolores resolubles</text>
          {points.map((p) => (
            <g key={p.id} className="viz-dot" tabIndex={0} role="button" aria-label={p.label}
              onClick={() => onSelect?.(p.id)} onKeyDown={(e) => e.key === "Enter" && onSelect?.(p.id)}
              onPointerMove={(e) => show(e, p.detail)}
              onFocus={(e) => { const r = (e.currentTarget as SVGGElement).getBoundingClientRect(); show({ clientX: r.left + r.width / 2, clientY: r.top }, p.detail); }}
              onBlur={hide}>
              <circle cx={x(p.x)} cy={y(p.y)} r={12} fill="transparent" />
              <circle cx={x(p.x)} cy={y(p.y)} r={5} fill={p.color} stroke="#111a2e" strokeWidth={2} />
            </g>
          ))}
        </svg>
        {node}
      </div>
      <div className="viz-legend">
        {legend.map((l) => <span key={l.label}><i style={{ background: l.color }} />{l.label}</span>)}
        <span className="faint">Eje vertical: {yLabel}</span>
      </div>
    </div>
  );
}
