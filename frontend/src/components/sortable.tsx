import { useMemo, useState, type ReactNode } from "react";

// Tablas ordenables: un clic en el encabezado ordena por esa columna; otro clic invierte el sentido.
// Los vacíos (sin dato) quedan siempre al final, ordene como ordene.

export type SortDir = "asc" | "desc";
export type SortValue = string | number | boolean | null | undefined;

export interface Column<T> {
  key: string;
  label: ReactNode;
  value: (row: T) => SortValue;
  align?: "right";
  title?: string;
  firstDir?: SortDir; // sentido del primer clic: los números arrancan de mayor a menor
}

export interface SortState {
  key: string;
  dir: SortDir;
}

const empty = (v: SortValue) => v == null || v === "" || (typeof v === "number" && Number.isNaN(v));

export function compareValues(a: SortValue, b: SortValue): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b);
  return String(a).localeCompare(String(b), "es", { sensitivity: "base", numeric: true });
}

export function sortRows<T>(rows: T[], column: Column<T> | undefined, dir: SortDir): T[] {
  if (!column) return rows;
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((x, y) => {
    const a = column.value(x);
    const b = column.value(y);
    if (empty(a) || empty(b)) return empty(a) === empty(b) ? 0 : empty(a) ? 1 : -1;
    return compareValues(a, b) * sign;
  });
}

export function useSort<T>(rows: T[], columns: Column<T>[], initial: SortState) {
  const [sort, setSort] = useState<SortState>(initial);
  const sorted = useMemo(() => sortRows(rows, columns.find((c) => c.key === sort.key), sort.dir), [rows, columns, sort]);
  const toggle = (key: string) =>
    setSort((prev) => (prev.key === key
      ? { key, dir: prev.dir === "asc" ? "desc" : "asc" }
      : { key, dir: columns.find((c) => c.key === key)?.firstDir ?? "asc" }));
  return { sorted, sort, toggle };
}

export function SortableTh<T>({ column, sort, onSort }: { column: Column<T>; sort: SortState; onSort: (key: string) => void }) {
  const active = sort.key === column.key;
  return (
    <th className={column.align === "right" ? "right" : undefined} title={column.title}
      aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" className={`th-sort${active ? " active" : ""}${column.align === "right" ? " right" : ""}`} onClick={() => onSort(column.key)}>
        <span>{column.label}</span>
        <span className="sort-arrow" aria-hidden>{active ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}</span>
      </button>
    </th>
  );
}

// Encabezado completo de una tabla ordenable (las columnas sin `value` no ordenan).
export function SortableHead<T>({ columns, sort, onSort, before, after }: {
  columns: Column<T>[];
  sort: SortState;
  onSort: (key: string) => void;
  before?: ReactNode;
  after?: ReactNode;
}) {
  return (
    <thead>
      <tr>
        {before}
        {columns.map((c) => <SortableTh key={c.key} column={c} sort={sort} onSort={onSort} />)}
        {after}
      </tr>
    </thead>
  );
}
