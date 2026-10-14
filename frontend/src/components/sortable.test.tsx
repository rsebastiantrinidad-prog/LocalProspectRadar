import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { SortableHead, sortRows, useSort, type Column } from "./sortable";

interface Row { name: string; score: number | null }

const COLUMNS: Column<Row>[] = [
  { key: "name", label: "Nombre", value: (r) => r.name },
  { key: "score", label: "Puntaje", value: (r) => r.score, align: "right", firstDir: "desc" },
];
const ROWS: Row[] = [
  { name: "Zorro", score: 10 }, { name: "abeja", score: null }, { name: "Ñandú", score: 90 }, { name: "nutria", score: 40 },
];

describe("ordenar tablas", () => {
  it("números y textos en castellano; los vacíos siempre al final", () => {
    const byScore = (dir: "asc" | "desc") => sortRows(ROWS, COLUMNS[1], dir).map((r) => r.name);
    expect(byScore("desc")).toEqual(["Ñandú", "nutria", "Zorro", "abeja"]);
    expect(byScore("asc")).toEqual(["Zorro", "nutria", "Ñandú", "abeja"]);
    expect(sortRows(ROWS, COLUMNS[0], "asc").map((r) => r.name)).toEqual(["abeja", "nutria", "Ñandú", "Zorro"]);
    expect(sortRows(ROWS, undefined, "asc")).toBe(ROWS);
  });

  it("clic en el encabezado ordena; otro clic invierte; los números arrancan de mayor a menor", async () => {
    const user = userEvent.setup();
    function Table() {
      const { sorted, sort, toggle } = useSort(ROWS, COLUMNS, { key: "name", dir: "asc" });
      return (
        <table>
          <SortableHead columns={COLUMNS} sort={sort} onSort={toggle} />
          <tbody>{sorted.map((r) => <tr key={r.name}><td>{r.name}</td><td>{r.score}</td></tr>)}</tbody>
        </table>
      );
    }
    render(<Table />);
    const first = () => within(screen.getAllByRole("row")[1]).getAllByRole("cell")[0].textContent;
    expect(screen.getByRole("columnheader", { name: /Nombre/ })).toHaveAttribute("aria-sort", "ascending");
    expect(first()).toBe("abeja");

    await user.click(screen.getByRole("button", { name: /Puntaje/ }));
    expect(screen.getByRole("columnheader", { name: /Puntaje/ })).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByRole("columnheader", { name: /Nombre/ })).toHaveAttribute("aria-sort", "none");
    expect(first()).toBe("Ñandú");

    await user.click(screen.getByRole("button", { name: /Puntaje/ }));
    expect(first()).toBe("Zorro");

    await user.click(screen.getByRole("button", { name: /Nombre/ }));
    expect(first()).toBe("abeja");
  });
});
