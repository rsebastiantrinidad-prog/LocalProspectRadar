import { useCallback, useEffect, useRef, useState } from "react";

import { api, type Activity, type Lead, type Search, type SearchProgress } from "../api";

const MAX_ACTIVITY = 60;

function merge(current: Lead[], incoming: Lead[]): Lead[] {
  const byId = new Map(current.map((l) => [l.id, l]));
  for (const lead of incoming) byId.set(lead.id, { ...byId.get(lead.id), ...lead });
  return [...byId.values()];
}

// Una búsqueda: sus datos, sus resultados y, si está corriendo, el progreso en vivo (SSE).
// Primero se suscribe y recién al recibir la foto inicial pide los resultados ya guardados: así no se
// pierde ninguno que llegue en el medio (los repetidos se unen por id).
export function useSearchRun(runId: number | null) {
  const [search, setSearch] = useState<Search | null>(null);
  const [results, setResults] = useState<Lead[]>([]);
  const [progress, setProgress] = useState<SearchProgress | null>(null);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState(false);
  const alive = useRef(true);

  const reloadResults = useCallback(async (id: number) => {
    const rows = await api.results(id);
    if (alive.current) setResults((prev) => merge(prev, rows));
  }, []);

  useEffect(() => {
    alive.current = true;
    setSearch(null);
    setResults([]);
    setProgress(null);
    setActivity([]);
    setError(null);
    setLive(false);
    if (runId == null) return;
    let source: EventSource | null = null;

    const finish = async () => {
      source?.close();
      setLive(false);
      try {
        const [s] = await Promise.all([api.search(runId), reloadResults(runId)]);
        if (alive.current) setSearch(s);
      } catch (e) {
        if (alive.current) setError(e instanceof Error ? e.message : String(e));
      }
    };

    api.search(runId)
      .then((s) => {
        if (!alive.current) return;
        setSearch(s);
        if (s.status !== "running") return reloadResults(runId);
        setLive(true);
        source = new EventSource(`/api/searches/${runId}/events`);
        source.addEventListener("snapshot", (e) => {
          const data = JSON.parse((e as MessageEvent).data);
          if (data.finished) return;
          setProgress(data);
          setActivity((data.activity ?? []).slice(-MAX_ACTIVITY));
          reloadResults(runId).catch(() => undefined);
        });
        source.addEventListener("progress", (e) => setProgress(JSON.parse((e as MessageEvent).data)));
        source.addEventListener("activity", (e) =>
          setActivity((prev) => [...prev, JSON.parse((e as MessageEvent).data)].slice(-MAX_ACTIVITY)));
        source.addEventListener("result", (e) => setResults((prev) => merge(prev, [JSON.parse((e as MessageEvent).data)])));
        source.addEventListener("done", () => { finish(); });
        source.onerror = () => {
          // la conexión se cortó (p. ej. se reinició la API): se consulta el estado real
          if (source?.readyState === EventSource.CLOSED) finish();
        };
      })
      .catch((e) => alive.current && setError(e instanceof Error ? e.message : String(e)));

    return () => {
      alive.current = false;
      source?.close();
    };
  }, [runId, reloadResults]);

  const markSaved = useCallback((ids: string[], listId?: number | null) => {
    const set = new Set(ids);
    setResults((prev) => prev.map((l) => (set.has(l.id) ? { ...l, saved: true, saved_list_id: listId ?? l.saved_list_id } : l)));
  }, []);

  return { search, results, progress, activity, error, live, markSaved, setSearch };
}
