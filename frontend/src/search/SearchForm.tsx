import { useEffect, useState, type KeyboardEvent } from "react";

import type { AppConfig, ZonePreview } from "../api";
import { Alert, Card, Spinner } from "../components/ui";
import { num, plural } from "../format";
import { coordText, currentPosition, locationErrorText } from "./location";

export interface FormState {
  coord: string;
  radiusKm: number;
  categories: string[];
  limit: number;
  minReviews: number;          // 0 = sin mínimo
  maxReviews: number | null;   // null = sin tope
  minRating: number | null;    // estrellas, null = sin límite
  maxRating: number | null;
  stepKm: number;
  zoom: number;
  withReputation: boolean;
  showBrowser: boolean;
}

export function defaultForm(config: AppConfig | null): FormState {
  const d = config?.defaults;
  return {
    coord: "", radiusKm: d?.radius_km ?? 2, categories: [], limit: d?.limit ?? 50, minReviews: 0, maxReviews: null,
    minRating: null, maxRating: null,
    stepKm: d?.step_km ?? 1.2, zoom: d?.zoom ?? 15, withReputation: true, showBrowser: false,
  };
}

const MANY_SEARCHES = 150;

function CategoryPicker({ value, options, onChange }: { value: string[]; options: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const items = raw.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
    const next = [...value];
    for (const item of items) if (!next.includes(item)) next.push(item);
    onChange(next);
    setText("");
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault(); // Enter acá agrega un rubro; nunca lanza la búsqueda
      if (text.trim()) add(text);
    } else if (e.key === "Backspace" && !text && value.length) {
      onChange(value.slice(0, -1));
    }
  };
  return (
    <div className="field">
      <label htmlFor="f-rubros">Rubros</label>
      <div className="chips-input">
        {value.map((c) => (
          <span key={c} className="chip teal">
            {c}
            <button type="button" className="chip-x" aria-label={`Quitar ${c}`} onClick={() => onChange(value.filter((x) => x !== c))}>×</button>
          </span>
        ))}
        <input id="f-rubros" list="rubros-sugeridos" value={text} placeholder={value.length ? "" : "Todos los rubros comunes"}
          onChange={(e) => {
            // elegir una sugerencia de la lista la agrega directo
            if (options.includes(e.target.value)) add(e.target.value);
            else setText(e.target.value);
          }}
          onKeyDown={onKey} onBlur={() => text.trim() && add(text)} />
        <datalist id="rubros-sugeridos">
          {options.filter((o) => !value.includes(o)).map((o) => <option key={o} value={o} />)}
        </datalist>
      </div>
      <span className="hint">Escribí y apretá Enter. Vacío = los {options.length} rubros comunes.</span>
    </div>
  );
}

// Estrellas (1 a 5, con un decimal). Guarda su propio texto para poder escribir "3,5" sin que el valor intermedio
// ("3,") lo pise; vacío = sin límite.
function starsValue(text: string): number | null {
  if (text.trim() === "") return null;
  const n = Number(text.replace(",", "."));
  return Number.isNaN(n) ? null : Math.round(Math.min(5, Math.max(1, n)) * 10) / 10;
}

function StarsInput({ id, label, placeholder, value, onChange }: {
  id: string; label: string; placeholder: string; value: number | null; onChange: (v: number | null) => void;
}) {
  const [text, setText] = useState(value != null ? value.toLocaleString("es-AR") : "");
  useEffect(() => {
    if (starsValue(text) !== value) setText(value != null ? value.toLocaleString("es-AR") : "");
  }, [value]); // solo cuando cambia desde afuera (Repetir búsqueda)
  return (
    <input id={id} className="input num" type="text" inputMode="decimal" placeholder={placeholder} aria-label={label}
      value={text} onChange={(e) => { setText(e.target.value); onChange(starsValue(e.target.value)); }}
      onBlur={() => setText(value != null ? value.toLocaleString("es-AR") : "")} />
  );
}

export function SearchForm({ config, form, onChange, preview, previewError, previewLoading, busy, starting, error, onSubmit }: {
  config: AppConfig | null;
  form: FormState;
  onChange: (patch: Partial<FormState>) => void;
  preview: ZonePreview | null;
  previewError: string | null;
  previewLoading: boolean;
  busy: boolean;
  starting: boolean;
  error: string | null;
  onSubmit: () => void;
}) {
  const options = config?.default_categories ?? [];
  const [locating, setLocating] = useState(false);
  const [locationNote, setLocationNote] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const badRating = form.minRating != null && form.maxRating != null && form.maxRating < form.minRating;
  async function useMyLocation() {
    setLocating(true);
    setLocationNote(null);
    try {
      const here = await currentPosition();
      onChange({ coord: coordText(here) });
      setLocationNote({
        kind: "info",
        text: here.accuracyM != null && here.accuracyM > 500
          ? `Ubicación aproximada (±${Math.round(here.accuracyM)} m): si no es exacta, hacé clic en el mapa.`
          : "Listo: el centro es donde estás.",
      });
    } catch (e) {
      setLocationNote({ kind: "error", text: locationErrorText(e) });
    } finally {
      setLocating(false);
    }
  }
  const canSearch = !!preview && !previewError && !busy && !starting && !(form.maxReviews != null && form.maxReviews < form.minReviews)
    && !badRating;
  return (
    <Card title="Nueva búsqueda" subtitle="Pegá una coordenada o hacé clic en el mapa para elegir el centro.">
      {/* noValidate: los "step" de los números son solo para las flechitas; la API valida los valores */}
      <form className="stack" noValidate onSubmit={(e) => { e.preventDefault(); if (canSearch) onSubmit(); }}>
        <div className="field">
          <label htmlFor="f-coord">Coordenada central</label>
          <input id="f-coord" className="input" value={form.coord} placeholder="-31.4201, -64.1888" autoComplete="off"
            onChange={(e) => onChange({ coord: e.target.value })} />
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn btn-secondary btn-sm" disabled={locating} onClick={useMyLocation}>
              {locating ? "Buscando tu ubicación…" : "📍 Usar mi ubicación"}
            </button>
            {locationNote && (
              <span className={locationNote.kind === "error" ? "field-error" : "hint"} role={locationNote.kind === "error" ? "alert" : "status"}>
                {locationNote.text}
              </span>
            )}
          </div>
          {previewError ? <span className="field-error">{previewError}</span> : (
            <span className="hint">En Google Maps: clic derecho sobre el lugar → clic en las coordenadas para copiarlas. También acepta un link de Maps.</span>
          )}
        </div>

        <div className="field">
          <label htmlFor="f-radius">Radio (km)</label>
          <input id="f-radius" className="input num" type="number" min={0} max={config?.limits.max_radius_km ?? 50} step={0.5}
            value={form.radiusKm} onChange={(e) => onChange({ radiusKm: Math.max(0, Number(e.target.value) || 0) })} />
          <span className="hint">El círculo del mapa. 0 = una sola búsqueda en el punto.</span>
        </div>

        <CategoryPicker value={form.categories} options={options} onChange={(categories) => onChange({ categories })} />

        <div className="field">
          <span className="label">Reseñas en Google</span>
          <div className="row" style={{ gap: 8, alignItems: "center" }}>
            <input id="f-min-reviews" className="input num" type="number" min={0} step={10} placeholder="0" aria-label="Reseñas desde"
              value={form.minReviews || ""} onChange={(e) => onChange({ minReviews: Math.max(0, Number(e.target.value) || 0) })} />
            <span className="muted">a</span>
            <input id="f-max-reviews" className="input num" type="number" min={1} step={10} placeholder="sin tope" aria-label="Reseñas hasta"
              value={form.maxReviews ?? ""} onChange={(e) => onChange({ maxReviews: e.target.value === "" ? null : Math.max(1, Number(e.target.value) || 1) })} />
          </div>
          {form.maxReviews != null && form.maxReviews < form.minReviews ? (
            <span className="field-error">El máximo no puede ser menor que el mínimo.</span>
          ) : (
            <span className="hint">Solo trae negocios en ese rango (por ejemplo, 60 a 250). Vacío = sin filtro. El máximo de negocios cuenta solo los que entran.</span>
          )}
        </div>

        <div className="field">
          <span className="label">Estrellas</span>
          <div className="row" style={{ gap: 8, alignItems: "center" }}>
            <StarsInput id="f-min-rating" label="Estrellas desde" placeholder="1" value={form.minRating} onChange={(minRating) => onChange({ minRating })} />
            <span className="muted">a</span>
            <StarsInput id="f-max-rating" label="Estrellas hasta" placeholder="5" value={form.maxRating} onChange={(maxRating) => onChange({ maxRating })} />
          </div>
          {badRating ? (
            <span className="field-error">El máximo de estrellas no puede ser menor que el mínimo.</span>
          ) : (
            <span className="hint">Por ejemplo, 3,5 a 4,5: deja afuera a los impecables y a los de muy mala fama. Vacío = sin filtro.</span>
          )}
        </div>

        <div className="field">
          <label htmlFor="f-limit">Máximo de negocios</label>
          <input id="f-limit" className="input num" type="number" min={0} max={config?.limits.max_results ?? 5000} step={10}
            value={form.limit} onChange={(e) => onChange({ limit: Math.max(0, Number(e.target.value) || 0) })} />
          <span className="hint">0 = sin límite.</span>
        </div>

        <details>
          <summary>Opciones avanzadas</summary>
          <div className="stack" style={{ gap: 12 }}>
            <div className="field">
              <label htmlFor="f-step">Separación entre puntos de búsqueda (km)</label>
              <input id="f-step" className="input num" type="number" min={config?.limits.min_step_km ?? 0.3} max={config?.limits.max_step_km ?? 5} step={0.1}
                value={form.stepKm} onChange={(e) => onChange({ stepKm: Number(e.target.value) || 1.2 })} />
              <span className="hint">Menos distancia = más cobertura, pero más lento.</span>
            </div>
            <div className="field">
              <label htmlFor="f-zoom">Zoom de Maps</label>
              <input id="f-zoom" className="input num" type="number" min={12} max={18} value={form.zoom}
                onChange={(e) => onChange({ zoom: Math.min(18, Math.max(12, Number(e.target.value) || 15)) })} />
            </div>
            <label className="check">
              <input type="checkbox" checked={form.withReputation} onChange={(e) => onChange({ withReputation: e.target.checked })} />
              <span>Leer reputación: estrellas, % de quejas y reseñas visibles (suma ~3 s por negocio)</span>
            </label>
            <label className="check">
              <input type="checkbox" checked={form.showBrowser} onChange={(e) => onChange({ showBrowser: e.target.checked })} />
              <span>Mostrar el navegador mientras busca</span>
            </label>
          </div>
        </details>

        {preview && !previewError && (
          <div className="zone-summary">
            <div>{plural(preview.points_total, "punto de búsqueda", "puntos de búsqueda")} × {plural(preview.categories, "rubro", "rubros")}</div>
            <strong>= {plural(preview.searches, "búsqueda", "búsquedas")} en Maps</strong>
          </div>
        )}
        {preview && form.categories.length === 0 && (
          <Alert kind="info">Sin rubros elegidos se recorren los {preview.categories} rubros comunes.</Alert>
        )}
        {preview && preview.searches > MANY_SEARCHES && (
          <Alert kind="warning">Son {num(preview.searches)} búsquedas: puede tardar horas. Elegí menos rubros, una zona más chica o más separación entre puntos.</Alert>
        )}
        {error && <Alert kind="error">{error}</Alert>}

        <div className="row">
          <button type="submit" className="btn btn-primary" disabled={!canSearch}>{starting ? "Iniciando…" : "Buscar negocios"}</button>
          {previewLoading && <Spinner />}
          {!form.coord.trim() && <span className="small faint">Falta la coordenada.</span>}
        </div>
      </form>
    </Card>
  );
}
