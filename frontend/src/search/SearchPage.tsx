import { useEffect, useMemo, useState } from "react";

import { api, type AppConfig, type ZonePreview } from "../api";
import { Alert } from "../components/ui";
import type { Go } from "../App";
import { MapView, type MapZone } from "./MapView";
import { defaultForm, SearchForm, type FormState } from "./SearchForm";
import { errorText, takeDraft } from "./shared";

const PREVIEW_DELAY_MS = 350;

// Vista previa de la zona: la API valida la coordenada y devuelve la grilla que va a recorrer el buscador.
function useZonePreview(form: FormState) {
  const [preview, setPreview] = useState<ZonePreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const { coord, radiusKm, stepKm, categories } = form;
  useEffect(() => {
    if (!coord.trim()) {
      setPreview(null);
      setError(null);
      return;
    }
    let alive = true;
    setLoading(true);
    const timer = setTimeout(() => {
      api.zonePreview({ zone: { mode: "coord", coord, shape: "circle", radius_km: radiusKm }, step_km: stepKm, categories })
        .then((p) => { if (alive) { setPreview(p); setError(null); } })
        .catch((e) => { if (alive) { setPreview(null); setError(errorText(e)); } })
        .finally(() => alive && setLoading(false));
    }, PREVIEW_DELAY_MS);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [coord, radiusKm, stepKm, categories]);
  return { preview, error, loading };
}

export function SearchPage({ go }: { go: Go }) {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [form, setForm] = useState<FormState>(() => takeDraft() ?? defaultForm(null));
  const [activeId, setActiveId] = useState<number | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showPoints, setShowPoints] = useState(true);
  const { preview, error: previewError, loading: previewLoading } = useZonePreview(form);

  useEffect(() => {
    api.config()
      .then((c) => { setConfig(c); setForm((f) => (f.coord ? f : defaultForm(c))); })
      .catch((e) => setLoadError(errorText(e)));
    api.active().then((a) => setActiveId(a.active?.run_id ?? null)).catch(() => undefined);
  }, []);

  const zone: MapZone | null = useMemo(
    () => (preview ? { center: preview.center, shape: preview.shape, radiusKm: preview.radius_km, bbox: preview.bbox, points: preview.points } : null),
    [preview],
  );

  async function start() {
    setStarting(true);
    setStartError(null);
    try {
      const search = await api.startSearch({
        categories: form.categories,
        zone: { mode: "coord", coord: form.coord, shape: "circle", radius_km: form.radiusKm },
        limit: form.limit, min_reviews: form.minReviews, max_reviews: form.maxReviews,
        min_rating: form.minRating, max_rating: form.maxRating, step_km: form.stepKm, zoom: form.zoom, with_reputation: form.withReputation, show_browser: form.showBrowser,
      });
      go("busquedas", search.id);
    } catch (e) {
      setStartError(errorText(e));
      setStarting(false);
    }
  }

  return (
    <div className="page page-wide">
      <div className="page-header">
        <div>
          <h1>Buscar negocios</h1>
          <p>Marcá una zona en el mapa y encontrá los negocios que hay: si tienen web propia, solo redes o nada, y qué tan quejados están.</p>
        </div>
      </div>

      {loadError && <Alert kind="error">{loadError}</Alert>}
      {activeId != null && (
        <div style={{ marginBottom: 16 }}>
          <Alert kind="warning">
            Hay una búsqueda en curso (#{activeId}). Se hace una por vez:{" "}
            <a href={`#/busquedas/${activeId}`} onClick={(e) => { e.preventDefault(); go("busquedas", activeId); }}>ver su progreso</a>.
          </Alert>
        </div>
      )}

      <div className="search-layout">
        <SearchForm config={config} form={form} onChange={(patch) => setForm((f) => ({ ...f, ...patch }))}
          preview={preview} previewError={previewError} previewLoading={previewLoading}
          busy={activeId != null} starting={starting} error={startError} onSubmit={start} />

        <div className="map-wrap">
          <MapView zone={zone} showPoints={showPoints} markers={[]} selectedId={null}
            fitKey={`zona:${JSON.stringify([preview?.center, preview?.radius_km])}`}
            onPick={(lat, lon) => setForm((f) => ({ ...f, coord: `${lat.toFixed(6)}, ${lon.toFixed(6)}` }))} />
          {preview && preview.points.length > 1 && (
            <label className="map-toggle check small">
              <input type="checkbox" checked={showPoints} onChange={(e) => setShowPoints(e.target.checked)} />
              <span>Ver puntos de búsqueda</span>
            </label>
          )}
          {!preview && <div className="map-hint">Hacé clic en el mapa para elegir el centro de la zona</div>}
        </div>
      </div>
    </div>
  );
}
