import { useEffect, useMemo, useState } from "react";

import { api, type DeepRun, type GroqPlan, type SectorEstimate, type SectorIn, type ZonePreview } from "../api";
import { Alert, Card, Spinner } from "../components/ui";
import { clock, minutes, num, seconds, usd } from "../format";
import { MapView, type MapZone } from "../search/MapView";

// Antes de gastar en Apify: ¿alcanza el cupo diario de Groq para leer todo lo que se va a comprar?
function GroqQuota({ g, onFit }: { g: GroqPlan; onFit: (patch: { max_businesses?: number; reviews_per_business?: number }) => void }) {
  const until = g.wait_s ? clock(new Date(Date.now() + g.wait_s * 1000).toISOString()) : null;
  return (
    <div className={`quota-box${g.fits ? "" : " short"}`} role="group" aria-label="Cupo de Groq">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="filter-label">Cupo diario de Groq (gratis)</span>
        <span className="small muted">~{num(g.available)} de {num(g.daily_limit)} tokens disponibles{g.calibrated ? "" : " (estimado)"}</span>
      </div>
      <div className="quota-bar" aria-hidden>
        <span className="quota-available" style={{ width: `${Math.min(100, (g.available / g.daily_limit) * 100)}%` }} />
        <span className="quota-needed" style={{ left: `${Math.min(100, (g.tokens_needed / g.daily_limit) * 100)}%` }} />
      </div>
      {g.fits ? (
        <span className="small muted">
          Entra: necesita hasta {num(g.tokens_needed)} tokens ({num(g.reviews)} reseñas a ~{num(g.tokens_per_review)} cada una).
        </span>
      ) : (
        <Alert kind="warning">
          <div className="stack" style={{ gap: 8 }}>
            <span>
              <strong>No entra en el cupo de hoy.</strong> Necesita hasta {num(g.tokens_needed)} tokens ({num(g.reviews)} reseñas)
              y quedan ~{num(g.available)}: alcanzan para unas {num(g.reviews_now)}. Lo demás se pagaría en Apify y quedaría
              esperando la recarga del cupo (~{num(g.per_hour)} tokens por hora): unas {seconds(g.extra_s)} más.
              {g.wait_s != null ? ` O esperá hasta las ${until} (en ${seconds(g.wait_s)}): ahí entra completo.` : " Ni con el cupo lleno de un día entra completo: conviene achicarlo."}
            </span>
            {(g.suggest?.max_businesses || g.suggest?.reviews_per_business) && (
              <div className="row wrap" style={{ gap: 8 }}>
                <span className="small">Para que entre hoy:</span>
                {g.suggest.max_businesses && (
                  <button className="btn btn-secondary btn-sm" onClick={() => onFit({ max_businesses: g.suggest!.max_businesses! })}>
                    Analizar {g.suggest.max_businesses} negocios
                  </button>
                )}
                {g.suggest.reviews_per_business && (
                  <button className="btn btn-secondary btn-sm" onClick={() => onFit({ reviews_per_business: g.suggest!.reviews_per_business! })}>
                    {g.suggest.reviews_per_business} reseñas por negocio
                  </button>
                )}
              </div>
            )}
          </div>
        </Alert>
      )}
    </div>
  );
}

const DEFAULTS = { radius_km: 3, discover_limit: 60, max_businesses: 25, reviews_per_business: 30, max_stars: 3, min_negatives: 3 };
const DISCOVER_STEP_KM = 2; // la misma separación que usa el relevamiento del sector
const DELAY_MS = 400;

type Numbers = typeof DEFAULTS;

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function NumberField({ id, label, hint, value, min, max, step = 1, onChange }: {
  id: string; label: string; hint: string; value: number; min: number; max: number; step?: number; onChange: (v: number) => void;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input num" type="number" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(Math.min(max, Math.max(min, Number(e.target.value) || min)))} />
      <span className="hint">{hint}</span>
    </div>
  );
}

// Llama a la API cuando el usuario deja de escribir; devuelve el último resultado válido y el error.
function useDebounced<T>(key: string | null, load: () => Promise<T>) {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (key == null) {
      setValue(null);
      setError(null);
      return;
    }
    let alive = true;
    const timer = setTimeout(() => {
      load().then((v) => { if (alive) { setValue(v); setError(null); } })
        .catch((e) => { if (alive) { setValue(null); setError(errorText(e)); } });
    }, DELAY_MS);
    return () => { alive = false; clearTimeout(timer); };
  }, [key]); // `key` resume todo lo que usa `load`: se vuelve a pedir solo si cambió
  return { value, error };
}

export function NewAnalysis({ running, onStarted, onOpen }: {
  running: DeepRun | null;
  onStarted: (run: DeepRun) => void;
  onOpen: (id: number) => void;
}) {
  const [categories, setCategories] = useState<string[]>([]);
  const [category, setCategory] = useState("");
  const [coord, setCoord] = useState("");
  const [nums, setNums] = useState<Numbers>(DEFAULTS);
  const [maxCost, setMaxCost] = useState<number | null>(null); // null = usar el sugerido
  const [accepted, setAccepted] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.config().then((c) => setCategories(c.default_categories)).catch(() => undefined);
  }, []);

  const body: SectorIn = { category: category.trim(), coord: coord.trim(), ...nums };
  const ready = body.category.length >= 2 && body.coord.length > 0;

  const zoneKey = coord.trim() ? JSON.stringify([coord.trim(), nums.radius_km]) : null;
  const zone = useDebounced<ZonePreview>(zoneKey, () => api.zonePreview({
    zone: { mode: "coord", coord: coord.trim(), shape: "circle", radius_km: nums.radius_km }, step_km: DISCOVER_STEP_KM, categories: [category.trim()].filter(Boolean),
  }));
  const estimate = useDebounced<SectorEstimate>(ready ? JSON.stringify(body) : null, () => api.estimate(body));
  const est = estimate.value;

  const mapZone: MapZone | null = useMemo(() => zone.value
    ? { center: zone.value.center, shape: "circle", radiusKm: zone.value.radius_km, bbox: null, points: zone.value.points }
    : null, [zone.value]);

  const cost = maxCost ?? est?.suggested_max_cost_usd ?? 0;
  const missing = est ? [!est.integrations.apify && "APIFY_TOKEN", !est.integrations.groq && "GROQ_API_KEY"].filter(Boolean) : [];
  const blocked = !!running || !!est?.busy.search || missing.length > 0;
  const canStart = ready && !!est && !zone.error && accepted && cost > 0 && !blocked && !starting;

  const set = (key: keyof Numbers) => (v: number) => { setNums((n) => ({ ...n, [key]: v })); setMaxCost(null); setAccepted(false); };
  const fit = (patch: Partial<Numbers>) => { setNums((n) => ({ ...n, ...patch })); setMaxCost(null); setAccepted(false); };
  const short = est?.groq && !est.groq.fits;

  async function start() {
    setStarting(true);
    setError(null);
    try {
      onStarted(await api.start({ ...body, max_cost_usd: cost }));
    } catch (e) {
      setError(errorText(e));
      setStarting(false);
    }
  }

  return (
    <div className="sector-new">
      <div className="stack">
        <Card title="1. Rubro y zona" subtitle="El análisis busca sus propios negocios en Maps: no depende de tus búsquedas.">
          <div className="stack" style={{ gap: 14 }}>
            <div className="field">
              <label htmlFor="s-rubro">Rubro</label>
              <input id="s-rubro" className="input" list="s-rubros" value={category} placeholder="veterinarias, peluquerías, gimnasios…"
                onChange={(e) => { setCategory(e.target.value); setAccepted(false); }} autoComplete="off" />
              <datalist id="s-rubros">{categories.map((c) => <option key={c} value={c} />)}</datalist>
            </div>
            <div className="field">
              <label htmlFor="s-coord">Coordenada central</label>
              <input id="s-coord" className="input" value={coord} placeholder="-31.4201, -64.1888" autoComplete="off"
                onChange={(e) => { setCoord(e.target.value); setAccepted(false); }} />
              {zone.error ? <span className="field-error">{zone.error}</span> : <span className="hint">Pegala desde Google Maps o hacé clic en el mapa.</span>}
            </div>
            <NumberField id="s-radio" label="Radio (km)" hint="Cuanto más grande, más negocios distintos." value={nums.radius_km} min={0.5} max={30} step={0.5} onChange={set("radius_km")} />
          </div>
        </Card>

        <Card title="2. Cuántos casos" subtitle="Más casos, conclusiones más firmes: el relevamiento es gratis; lo que cuesta son las reseñas.">
          <div className="stack" style={{ gap: 14 }}>
            <NumberField id="s-relevar" label="Negocios a relevar en Maps" hint="Gratis. Se lee cuántas reseñas negativas tiene cada uno." value={nums.discover_limit} min={5} max={300} onChange={set("discover_limit")} />
            <NumberField id="s-analizar" label="Negocios a analizar" hint="De los relevados, los que tienen más reseñas negativas." value={nums.max_businesses} min={1} max={100} onChange={set("max_businesses")} />
            <NumberField id="s-resenas" label="Reseñas negativas por negocio" hint="Tope por negocio: más reseñas, más costo." value={nums.reviews_per_business} min={5} max={200} step={5} onChange={set("reviews_per_business")} />
            <div className="field">
              <label htmlFor="s-stars">Cuenta como negativa</label>
              <select id="s-stars" className="select" value={nums.max_stars} onChange={(e) => set("max_stars")(Number(e.target.value))}>
                <option value={1}>Solo 1★</option>
                <option value={2}>1 y 2★</option>
                <option value={3}>De 1 a 3★</option>
              </select>
            </div>
          </div>
        </Card>

        <Card title="3. Costo y confirmación">
          {!ready ? <p className="muted small" style={{ margin: 0 }}>Completá el rubro y la coordenada para ver el costo.</p> : !est ? (
            estimate.error ? <Alert kind="error">{estimate.error}</Alert> : <Spinner label="Calculando…" />
          ) : (
            <div className="stack" style={{ gap: 12 }}>
              <div className="stats" style={{ gridTemplateColumns: "1fr 1fr" }}>
                <div className="stat"><div className="stat-label">Costo máximo</div><div className="stat-value accent">{usd(est.max_cost_usd)}</div>
                  <div className="stat-hint">hasta {num(est.max_reviews)} reseñas</div></div>
                <div className="stat"><div className="stat-label">Tiempo estimado</div><div className="stat-value">{minutes(est.minutes.total)}</div>
                  <div className="stat-hint">relevar {minutes(est.minutes.discover)} · analizar {minutes(est.minutes.analysis)}</div></div>
              </div>
              <span className="small faint">Es el máximo: solo se compran las reseñas negativas que existan y las que ya tenés guardadas no se vuelven a pagar.</span>
              {est.groq && <GroqQuota g={est.groq} onFit={fit} />}
              {missing.length > 0 && <Alert kind="error">Falta configurar <strong>{missing.join(" y ")}</strong> en el archivo <code>.env</code>.</Alert>}
              {est.busy.search && <Alert kind="warning">Hay una búsqueda de negocios en curso: el buscador de Maps corre de a uno. Esperá a que termine.</Alert>}
              {running && (
                <Alert kind="warning">Ya hay un análisis en curso (#{running.id}).{" "}
                  <a href={`#/sector/${running.id}`} onClick={(e) => { e.preventDefault(); onOpen(running.id); }}>Ver su progreso</a>.
                </Alert>
              )}
              <div className="row wrap" style={{ alignItems: "flex-end", gap: 16 }}>
                <div className="field" style={{ width: 190 }}>
                  <label htmlFor="s-max">Gasto máximo en Apify (USD)</label>
                  <input id="s-max" className="input num" type="number" min={0.01} step={0.01} value={cost}
                    onChange={(e) => { setMaxCost(Number(e.target.value)); setAccepted(false); }} />
                </div>
                <label className="check" style={{ maxWidth: 360 }}>
                  <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} disabled={cost <= 0} />
                  <span>Confirmo usar hasta <strong>{usd(cost)}</strong> de mi crédito de Apify{short ? ", aunque no entre en el cupo de Groq de hoy" : ""}.</span>
                </label>
              </div>
              {cost < est.max_cost_usd && cost > 0 && (
                <span className="small muted">Con ese tope, si hace falta se analizan menos negocios (se dejan afuera los menos quejados).</span>
              )}
              {error && <Alert kind="error">{error}</Alert>}
              <div className="row">
                <button className="btn btn-primary" disabled={!canStart} onClick={start}>{starting ? "Iniciando…" : "Iniciar análisis"}</button>
                <span className="small faint">Podés detenerlo cuando quieras: lo ya hecho queda guardado.</span>
              </div>
            </div>
          )}
        </Card>
      </div>

      <div className="map-wrap">
        <MapView zone={mapZone} showPoints markers={[]} selectedId={null} fitKey={`sector:${zoneKey ?? ""}`}
          onPick={(lat, lon) => { setCoord(`${lat.toFixed(6)}, ${lon.toFixed(6)}`); setAccepted(false); }} />
        {!mapZone && <div className="map-hint">Hacé clic en el mapa para elegir el centro de la zona</div>}
      </div>
    </div>
  );
}
