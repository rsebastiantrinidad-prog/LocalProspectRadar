import { useEffect, useMemo, useState } from "react";

import { api, type AppConfig, type Lead, type Search } from "../api";
import { Alert, Card, EditableLabel, Spinner } from "../components/ui";
import type { Go } from "../App";
import { dateTime, num } from "../format";
import { LiveProgress } from "./LiveProgress";
import { MapView, type MapMarker } from "./MapView";
import { ResultsTable } from "./ResultsTable";
import { categoriesText, errorText, formFromSearch, Legend, popupFor, reviewRangeText, SearchStatusChip, setDraft } from "./shared";
import { useSearchRun } from "./useSearchRun";
import { hasPosition, WEB, zoneFromParams } from "./web";

function Summary({ search, results, config, go, onRenamed }: {
  search: Search; results: Lead[]; config: AppConfig | null; go: Go; onRenamed: (s: Search) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const noWeb = results.filter((l) => l.website_type !== "custom_domain").length;
  const withRep = results.filter((l) => l.reputation?.total).length;
  const repeat = formFromSearch(search, config);
  const running = search.status === "running";

  async function remove() {
    if (!window.confirm(`¿Eliminar la búsqueda #${search.id} del historial? Los negocios que guardaste en Mis prospectos no se tocan.`)) return;
    setDeleting(true);
    try {
      await api.deleteSearch(search.id);
      go("busquedas");
    } catch (e) {
      setError(errorText(e));
      setDeleting(false);
    }
  }

  async function rename(label: string) {
    onRenamed(await api.renameSearch(search.id, label));
  }

  return (
    <Card
      title={
        <EditableLabel value={search.label || `Búsqueda #${search.id}`} placeholder={`Búsqueda #${search.id}`}
          aria-label="Nombre de la búsqueda" onSave={rename} />
      }
      subtitle={[search.label ? `#${search.id} · ${search.zone}` : search.zone, reviewRangeText(search.params)].filter(Boolean).join(" · ")}
    >
      <div className="stack" style={{ gap: 12 }}>
        <div className="row wrap small">
          <SearchStatusChip status={search.status} />
          <span className="muted">{dateTime(search.started_at)}</span>
        </div>
        <div className="small"><span className="muted">Rubros:</span> {categoriesText(search.categories, 6)}</div>
        <div className="stats" style={{ gridTemplateColumns: "1fr 1fr" }}>
          <div className="stat"><div className="stat-label">Negocios</div><div className="stat-value">{num(results.length)}</div></div>
          <div className="stat"><div className="stat-label">Sin web propia</div><div className="stat-value accent">{num(noWeb)}</div></div>
        </div>
        {!running && results.length > 0 && withRep === 0 && (
          <span className="small faint">Sin datos de reputación: es una búsqueda anterior a esa función. Repetila para obtenerlos.</span>
        )}
        {error && <Alert kind="error">{error}</Alert>}
        <div className="row wrap">
          <button className="btn btn-secondary btn-sm" disabled={!repeat || running}
            title={repeat ? "Carga la misma zona y rubros en Buscar negocios" : "Esta búsqueda fue por texto: no tiene coordenada"}
            onClick={() => { if (repeat) { setDraft(repeat); go("buscar"); } }}>
            Repetir esta búsqueda
          </button>
          <button className="btn btn-ghost btn-sm" disabled={running || deleting} onClick={remove}>
            {deleting ? "Eliminando…" : "Eliminar del historial"}
          </button>
        </div>
      </div>
    </Card>
  );
}

export function SearchRunPage({ runId, go }: { runId: number; go: Go }) {
  const run = useSearchRun(runId);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.config().then(setConfig).catch(() => undefined);
  }, []);
  useEffect(() => {
    setSelectedId(null);
    setStopping(false);
  }, [runId]);

  const zone = useMemo(() => (run.search ? zoneFromParams(run.search.params) : null), [run.search]);
  const markers: MapMarker[] = useMemo(
    () => run.results.filter(hasPosition).map((l) => ({
      id: l.id, lat: l.latitude, lon: l.longitude, color: WEB[l.website_type].color, title: l.name, popup: () => popupFor(l),
    })),
    [run.results],
  );
  const running = run.search?.status === "running";

  async function stop() {
    setStopping(true);
    try {
      await api.stopSearch(runId);
    } catch (e) {
      setStopping(false);
      setError(errorText(e));
    }
  }

  return (
    <div className="page page-wide">
      <div className="page-header">
        <div>
          <a className="back-link" href="#/busquedas" onClick={(e) => { e.preventDefault(); go("busquedas"); }}>← Búsquedas</a>
          <h1>{running ? "Buscando negocios…" : "Resultados de la búsqueda"}</h1>
          <p>Elegí los negocios que te interesan y guardalos en Mis prospectos para hacerles el seguimiento.</p>
        </div>
        <button className="btn btn-secondary" onClick={() => go("buscar")}>Nueva búsqueda</button>
      </div>

      {(run.error || error) && <div style={{ marginBottom: 16 }}><Alert kind="error">{run.error ?? error}</Alert></div>}

      <div className="search-layout">
        <div className="stack">
          {run.search ? <Summary search={run.search} results={run.results} config={config} go={go} onRenamed={run.setSearch} /> : !run.error && <Card><Spinner label="Cargando búsqueda…" /></Card>}
        </div>
        <div className="map-wrap">
          <MapView zone={zone} showPoints={false} markers={markers} selectedId={selectedId} onMarkerClick={setSelectedId}
            fitKey={`run:${runId}:${markers.length ? "con negocios" : "sin negocios"}:${run.search?.status ?? ""}`} />
          {markers.length > 0 && <Legend />}
        </div>
      </div>

      <div className="stack" style={{ marginTop: 18 }}>
        {running && <LiveProgress progress={run.progress} activity={run.activity} results={run.results.length} stopping={stopping} onStop={stop} />}
        {run.search && (
          <ResultsTable runId={runId} leads={run.results} live={running} selectedId={selectedId} onSelect={setSelectedId}
            onSaved={run.markSaved} onOpenProspects={() => go("prospectos")} />
        )}
      </div>
    </div>
  );
}
