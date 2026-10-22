import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BoardStage, Lead, ProspectList } from "../api";
import { ProspectsPage } from "./ProspectsPage";
import { entryOf, mergedStages, stageInfo, STATUSES, stagesOf } from "./statuses";
import { mockApi } from "../test-utils";

function prospect(id: string, name: string, list_id: number, status: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "ferreterias", detected_category: "Ferretería", address: "Calle 1", phone: "351 555",
    raw_website: null, website_type: "none", rating: 4.2, reviews_count: 50, latitude: -31.4, longitude: -64.2,
    maps_url: "https://maps.google.com/?cid=9", lead_score: 90, distance_km: null, status, note: null,
    status_updated_at: null, reputation: null, list_id, ...extra,
  };
}

let nextId = 100;
function col(key: string, label: string, extra: Partial<BoardStage> = {}): BoardStage {
  return { id: nextId++, key, label, color: "#6b9cff", help: null, position: 0, open: true, entry: false, count: 0, ...extra };
}

function list(id: number, name: string, stages: BoardStage[]): ProspectList {
  return { id, name, description: null, position: id, created_at: "2026-10-21T10:00:00Z", count: 0,
    stages: stages.map((s, i) => ({ ...s, position: i })) };
}

function drag(card: HTMLElement, column: HTMLElement) {
  const data = new Map<string, string>();
  const dataTransfer = { setData: (k: string, v: string) => data.set(k, v), getData: (k: string) => data.get(k) ?? "", effectAllowed: "" };
  fireEvent.dragStart(card, { dataTransfer });
  fireEvent.dragOver(column, { dataTransfer });
  fireEvent.drop(column, { dataTransfer });
  fireEvent.dragEnd(card, { dataTransfer });
}

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("columnas: cálculos", () => {
  it("cada lista con las suyas; sin columnas, las de siempre; en Todas se unen por clave", () => {
    expect(stagesOf(undefined).map((s) => s.key)).toEqual(["pendiente", "contactado", "propuesta", "cerrado", "rechazado", "freezado"]);
    const a = list(1, "A", [col("contactado", "Llamado"), col("pendiente", "Nuevos", { entry: true }), col("cerrado", "Ganado")]);
    const b = list(2, "B", [col("pendiente", "Pendiente", { entry: true }), col("visita", "Visita"), col("cerrado", "Cerrado")]);
    expect(entryOf(stagesOf(a)).key).toBe("pendiente");
    const merged = mergedStages([a, b]);
    expect(merged.map((s) => `${s.key}:${s.label}`)).toEqual(["contactado:Llamado", "pendiente:Nuevos", "cerrado:Ganado", "visita:Visita"]);
    expect(entryOf(merged).key).toBe("pendiente");
    // el historial nombra estados de otra lista o de columnas borradas
    expect(stageInfo("visita", stagesOf(a)).label).toBe("visita");
    expect(stageInfo("freezado", stagesOf(a)).label).toBe("Freezado");
    expect(stageInfo("cerrado", stagesOf(a)).label).toBe("Ganado");
    expect(STATUSES.filter((s) => s.open).map((s) => s.key)).toEqual(["pendiente", "contactado", "propuesta"]);
  });
});

describe("tablero con columnas propias", () => {
  it("muestra las columnas de la lista en su orden; colapsar una la achica, recibe tarjetas y se recuerda", async () => {
    const stages = [col("pendiente", "Por llamar", { entry: true }), col("reunion", "Reunión"), col("cerrado", "Ganado", { open: false })];
    const calls = mockApi({
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", stages)] }),
      "GET /api/prospects": () => ({ json: [prospect("a", "Ferretería Sur", 1, "pendiente"), prospect("b", "Bulonera", 1, "reunion"),
        prospect("c", "Pinturería", 1, "freezado")] }), // una columna que ya no está: se ve en la de entrada
      "PATCH /api/prospects/a": () => ({ json: prospect("a", "Ferretería Sur", 1, "cerrado") }),
      "GET /api/prospects/follow-ups": () => ({ json: { count: 0, due: 0, stale: 0, items: [] } }),
    });
    const { unmount } = render(<ProspectsPage go={() => undefined} listId={1} />);
    await screen.findByRole("button", { name: "Abrir Ferretería Sur" });
    const columns = screen.getAllByRole("region");
    expect(columns.map((c) => c.getAttribute("aria-label"))).toEqual(["Por llamar", "Reunión", "Ganado"]);
    expect(within(columns[0]).getByRole("button", { name: "Abrir Pinturería" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Colapsar la columna Ganado" }));
    const ganado = screen.getByRole("region", { name: "Ganado" });
    expect(ganado).toHaveClass("folded");
    expect(within(ganado).queryByText("Arrastrá acá")).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("lpr.kanban.collapsed")!)).toEqual({ 1: ["cerrado"] });

    drag(screen.getByRole("button", { name: "Abrir Ferretería Sur" }), ganado);
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH" && (c.body as { status: string }).status === "cerrado")).toBe(true));
    expect(within(ganado).getByText("1")).toBeInTheDocument(); // la cuenta sigue a la vista

    unmount();
    render(<ProspectsPage go={() => undefined} listId={1} />);
    await screen.findByRole("button", { name: "Abrir Bulonera" });
    expect(screen.getByRole("region", { name: "Ganado" })).toHaveClass("folded");
    fireEvent.click(screen.getByRole("button", { name: "Mostrar la columna Ganado" }));
    expect(screen.getByRole("region", { name: "Ganado" })).not.toHaveClass("folded");
  });

  it("en Todas no deja soltar una tarjeta en una columna que su lista no tiene", async () => {
    const calls = mockApi({
      "GET /api/prospect-lists": () => ({ json: [
        list(1, "General", [col("pendiente", "Pendiente", { entry: true }), col("contactado", "Contactado")]),
        list(2, "Norte", [col("pendiente", "Pendiente", { entry: true }), col("visita", "Visita")]),
      ] }),
      "GET /api/prospects": () => ({ json: [prospect("a", "Ferretería Sur", 1, "pendiente")] }),
    });
    render(<ProspectsPage go={() => undefined} />);
    await screen.findByRole("button", { name: "Abrir Ferretería Sur" });
    expect(screen.getAllByRole("region").map((c) => c.getAttribute("aria-label"))).toEqual(["Pendiente", "Contactado", "Visita"]);
    drag(screen.getByRole("button", { name: "Abrir Ferretería Sur" }), screen.getByRole("region", { name: "Visita" }));
    expect(await screen.findByText("«Ferretería Sur» está en la lista «General», que no tiene la columna «Visita».")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });
});

describe("panel de columnas", () => {
  function setup() {
    const stages = [col("pendiente", "Pendiente", { id: 1, entry: true }), col("contactado", "Contactado", { id: 2 }),
      col("freezado", "Freezado", { id: 3, open: false })];
    let current = list(1, "General", stages);
    const calls = mockApi({
      "GET /api/prospect-lists": () => ({ json: [current] }),
      "GET /api/prospects": () => ({ json: [prospect("a", "Ferretería Sur", 1, "freezado"), prospect("b", "Bulonera", 1, "pendiente")] }),
      "GET /api/prospects/follow-ups": () => ({ json: { count: 0, due: 0, stale: 0, items: [] } }),
      "PATCH /api/prospect-lists/1/stages/2": (body) => {
        current = list(1, "General", current.stages!.map((s) => (s.id === 2 ? { ...s, ...(body as object) } : s)));
        return { json: current };
      },
      "PUT /api/prospect-lists/1/stages/order": (body) => {
        const ids = (body as { ids: number[] }).ids;
        current = list(1, "General", ids.map((id) => current.stages!.find((s) => s.id === id)!));
        return { json: current };
      },
      "POST /api/prospect-lists/1/stages": (body) => {
        const b = body as { label: string; open: boolean };
        current = list(1, "General", [...current.stages!, col("visita", b.label, { id: 9, open: b.open })]);
        return { status: 201, json: current };
      },
      "DELETE /api/prospect-lists/1/stages/3": (_, url) => {
        calls.push({ method: "DELETE-QUERY", path: url.search, body: null });
        current = list(1, "General", current.stages!.filter((s) => s.id !== 3));
        return { json: { moved: 1 } };
      },
    });
    return calls;
  }

  it("renombrar, ordenar, agregar y borrar (eligiendo a dónde pasan sus prospectos)", async () => {
    const user = userEvent.setup();
    const calls = setup();
    render(<ProspectsPage go={() => undefined} listId={1} />);
    await screen.findByRole("button", { name: "Abrir Ferretería Sur" });
    await user.click(screen.getByRole("button", { name: "Columnas" }));
    const dialog = screen.getByRole("dialog", { name: "Columnas de General" });

    // la de entrada no se borra
    const entry = within(dialog).getByRole("listitem", { name: "Columna Pendiente" });
    expect(within(entry).getByText("Entrada")).toBeInTheDocument();
    expect(within(entry).queryByRole("button", { name: /Borrar/ })).not.toBeInTheDocument();

    const name = within(dialog).getByRole("textbox", { name: "Nombre de la columna Contactado" });
    await user.clear(name);
    await user.type(name, "Llamado{Enter}");
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ label: "Llamado" }));
    await within(dialog).findByRole("listitem", { name: "Columna Llamado" });

    await user.click(within(dialog).getByRole("button", { name: "Subir Llamado" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ ids: [2, 1, 3] }));
    const rows = within(dialog).getByRole("list", { name: "Columnas de la lista" });
    await waitFor(() => expect(within(rows).getAllByRole("listitem").map((li) => li.getAttribute("aria-label")))
      .toEqual(["Columna Llamado", "Columna Pendiente", "Columna Freezado"]));

    await user.type(within(dialog).getByRole("textbox", { name: "Nombre de la columna nueva" }), "Visita");
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Tipo de la columna nueva" }), "closed");
    await user.click(within(dialog).getByRole("button", { name: "＋ Agregar columna" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ label: "Visita", open: false }));
    await within(dialog).findByRole("listitem", { name: "Columna Visita" });

    // Freezado tiene un prospecto: se elige a qué columna pasa (propone la de entrada)
    await user.click(within(dialog).getByRole("button", { name: "Borrar la columna Freezado" }));
    const confirm = within(dialog).getByRole("group", { name: "Borrar Freezado" });
    expect(within(confirm).getByText(/Tiene 1 prospecto/)).toBeInTheDocument();
    expect(within(confirm).getByRole("combobox", { name: "Columna de destino" })).toHaveValue("1");
    await user.click(within(confirm).getByRole("button", { name: "Borrar columna" }));
    await waitFor(() => expect(within(dialog).queryByRole("listitem", { name: "Columna Freezado" })).not.toBeInTheDocument());
    const del = calls.find((c) => c.method === "DELETE");
    expect(del?.path).toBe("/api/prospect-lists/1/stages/3");
    expect(calls.find((c) => c.method === "DELETE-QUERY")?.path).toBe("?move_to=1");
    // se recargan los prospectos (el que estaba ahí cambió de columna)
    expect(calls.filter((c) => c.method === "GET" && c.path === "/api/prospects").length).toBeGreaterThan(1);
  });
});
