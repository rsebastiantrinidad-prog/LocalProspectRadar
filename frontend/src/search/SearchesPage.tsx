import { useEffect, useMemo, useState } from "react";

import { api, type Search } from "../api";
import { Alert, Card, Spinner } from "../components/ui";
import type { Go } from "../App";
import { dateTime, num } from "../format";
import { categoriesText, errorText, SearchStatusChip } from "./shared";

export function SearchesPage({ go }: { go: Go }) {
  const [searches, setSearches] = useState<Search[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");

  useEffect(() => {
    api.searches().then(setSearches).catch((e) => setError(errorText(e)));
  }, []);

  const shown = useMemo(() => {
    const q = text.trim().toLowerCase();
    return (searches ?? []).filter((s) => !q || `${s.zone} ${s.categories.join(" ")} #${s.id}`.toLowerCase().includes(q));
  }, [searches, text]);
  const totals = useMemo(() => ({
    businesses: (searches ?? []).reduce((n, s) => n + s.results_count, 0),
    noWeb: (searches ?? []).reduce((n, s) => n + (s.no_web_count ?? 0), 0),
  }), [searches]);

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1>Búsquedas</h1>
          <p>Todas tus búsquedas quedan guardadas con sus resultados. Abrí una para verla en el mapa y elegir prospectos.</p>
        </div>
        <button className="btn btn-primary" onClick={() => go("buscar")}>Nueva búsqueda</button>
      </div>

      {error && <Alert kind="error">{error}</Alert>}
      <Card
        title={searches ? `${num(searches.length)} búsquedas` : "Búsquedas"}
        subtitle={searches?.length ? `${num(totals.businesses)} negocios encontrados en total, ${num(totals.noWeb)} sin web propia.` : undefined}
        actions={searches?.length ? (
          <input className="input" style={{ width: 240 }} placeholder="Filtrar por zona o rubro…" value={text}
            onChange={(e) => setText(e.target.value)} aria-label="Filtrar búsquedas" />
        ) : undefined}
      >
        {searches == null ? <Spinner label="Cargando…" /> : searches.length === 0 ? (
          <div className="empty">
            <p>Todavía no hiciste ninguna búsqueda.</p>
            <button className="btn btn-primary" onClick={() => go("buscar")}>Buscar negocios</button>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Fecha</th>
                  <th>Zona</th>
                  <th>Rubros</th>
                  <th className="right">Negocios</th>
                  <th className="right" title="Sin web, solo redes o agregador">Sin web propia</th>
                  <th>Estado</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((s) => (
                  <tr key={s.id} className="clickable" onClick={() => go("busquedas", s.id)}>
                    <td className="num faint">{s.id}</td>
                    <td className="nowrap">{dateTime(s.started_at)}</td>
                    <td>
                      <a href={`#/busquedas/${s.id}`} onClick={(e) => { e.preventDefault(); go("busquedas", s.id); }}>{s.zone}</a>
                    </td>
                    <td className="muted">{categoriesText(s.categories)}</td>
                    <td className="right num">{num(s.results_count)}</td>
                    <td className="right num"><strong className={s.no_web_count ? "text-orange" : ""}>{num(s.no_web_count ?? 0)}</strong></td>
                    <td><SearchStatusChip status={s.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
