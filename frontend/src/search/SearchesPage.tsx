import { useEffect, useMemo, useState } from "react";

import { api, type Search } from "../api";
import { SortableHead, useSort, type Column } from "../components/sortable";
import { Alert, Card, EditableLabel, Spinner } from "../components/ui";
import type { Go } from "../App";
import { dateTime, num } from "../format";
import { categoriesText, errorText, reviewRangeText, SearchStatusChip } from "./shared";

const STATUS_ORDER = ["running", "done", "stopped", "error"];

const COLUMNS: Column<Search>[] = [
  { key: "id", label: "#", value: (s) => s.id, firstDir: "desc" },
  { key: "date", label: "Fecha", value: (s) => s.started_at, firstDir: "desc" },
  { key: "zone", label: "Nombre", value: (s) => s.label || s.zone },
  { key: "categories", label: "Rubros", value: (s) => s.categories.join(", ") },
  { key: "results", label: "Negocios", value: (s) => s.results_count, align: "right", firstDir: "desc" },
  { key: "noweb", label: "Sin web propia", value: (s) => s.no_web_count ?? 0, align: "right", firstDir: "desc", title: "Sin web, solo redes o agregador" },
  { key: "status", label: "Estado", value: (s) => STATUS_ORDER.indexOf(s.status) },
];

export function SearchesPage({ go }: { go: Go }) {
  const [searches, setSearches] = useState<Search[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");

  useEffect(() => {
    api.searches().then(setSearches).catch((e) => setError(errorText(e)));
  }, []);

  const filtered = useMemo(() => {
    const q = text.trim().toLowerCase();
    return (searches ?? []).filter((s) => !q || `${s.label ?? ""} ${s.zone} ${s.categories.join(" ")} #${s.id}`.toLowerCase().includes(q));
  }, [searches, text]);
  const { sorted: shown, sort, toggle } = useSort(filtered, COLUMNS, { key: "id", dir: "desc" });
  const rename = async (id: number, label: string) => {
    const updated = await api.renameSearch(id, label);
    setSearches((prev) => prev?.map((s) => (s.id === id ? updated : s)) ?? prev);
  };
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
              <SortableHead columns={COLUMNS} sort={sort} onSort={toggle} />
              <tbody>
                {shown.map((s) => (
                  <tr key={s.id} className="clickable" onClick={() => go("busquedas", s.id)}>
                    <td className="num faint">{s.id}</td>
                    <td className="nowrap">{dateTime(s.started_at)}</td>
                    <td>
                      <EditableLabel value={s.label || s.zone} placeholder="Nombre de la búsqueda"
                        aria-label={`Nombre de la búsqueda #${s.id}`} onSave={(label) => rename(s.id, label)}>
                        <a href={`#/busquedas/${s.id}`} onClick={(e) => { e.preventDefault(); go("busquedas", s.id); }}>
                          {s.label || s.zone}
                        </a>
                      </EditableLabel>
                      <div className="small faint">
                        {s.label ? s.zone : null}
                        {s.label && reviewRangeText(s.params) ? " · " : null}
                        {reviewRangeText(s.params)}
                      </div>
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
