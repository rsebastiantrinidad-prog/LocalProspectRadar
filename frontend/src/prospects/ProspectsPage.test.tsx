import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Lead } from "../api";
import { App } from "../App";
import { mockApi } from "../test-utils";

function prospect(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "veterinarias", detected_category: null, address: "Calle 1", phone: "351 555",
    raw_website: null, website_type: "none", rating: 4.2, reviews_count: 50, latitude: -31.4, longitude: -64.2,
    maps_url: "https://maps.google.com/?cid=9", lead_score: 90, distance_km: null, status: "pendiente", note: null,
    status_updated_at: null, reputation: null, ...extra,
  };
}

const SOL = prospect("a", "Veterinaria Sol");
const LUNA = prospect("b", "Clínica Luna", { status: "contactado", note: "Volver a llamar el lunes", query_category: "peluquerias" });

// arrastrar y soltar con un dataTransfer mínimo (jsdom no lo trae)
function dragTo(card: HTMLElement, column: HTMLElement) {
  const data = new Map<string, string>();
  const dataTransfer = { setData: (k: string, v: string) => data.set(k, v), getData: (k: string) => data.get(k) ?? "", effectAllowed: "" };
  fireEvent.dragStart(card, { dataTransfer });
  fireEvent.dragOver(column, { dataTransfer });
  fireEvent.drop(column, { dataTransfer });
}

beforeEach(() => {
  window.location.hash = "#/prospectos";
});
afterEach(() => vi.unstubAllGlobals());

const base = {
  "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
};

describe("Mis prospectos", () => {
  it("tablero con las seis columnas: arrastrar, abrir la ficha, mover, anotar y quitar", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL, LUNA] }),
      "PATCH /api/prospects/a": (body) => ({ json: { ...SOL, ...(body as object), status_updated_at: "2026-10-14T10:00:00Z" } }),
      "GET /api/prospects/a/events": () => ({ json: [
        { status: "propuesta", detail: "Antes: contactado", at: "2026-10-14T10:00:00Z" },
        { status: "pendiente", detail: "Guardado desde la búsqueda #12", at: "2026-10-13T21:00:00Z" },
      ] }),
      "POST /api/prospects/remove": () => ({ json: { removed: 1 } }),
    });
    render(<App />);

    const board = await screen.findByRole("region", { name: "Pendiente" });
    for (const col of ["Pendiente", "Contactado", "Propuesta enviada", "Cerrado", "Rechazado", "Freezado"]) {
      expect(screen.getByRole("region", { name: col })).toBeInTheDocument();
    }
    expect(within(board).getByText("Veterinaria Sol")).toBeInTheDocument();
    const contacted = screen.getByRole("region", { name: "Contactado" });
    expect(within(contacted).getByText("Volver a llamar el lunes")).toBeInTheDocument();

    // arrastrar a "Contactado": se mueve al instante y se guarda
    dragTo(screen.getByRole("button", { name: "Abrir Veterinaria Sol" }), contacted);
    expect(within(contacted).getByText("Veterinaria Sol")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ status: "contactado" });

    // filtros
    await user.selectOptions(screen.getByLabelText("Rubro"), "peluquerias");
    expect(screen.queryByText("Veterinaria Sol")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Rubro"), "");

    // ficha: mover con el selector, nota e historial
    await user.click(screen.getByRole("button", { name: "Abrir Veterinaria Sol" }));
    const drawer = await screen.findByRole("dialog", { name: "Prospecto: Veterinaria Sol" });
    expect(within(drawer).getByRole("link", { name: "Llamar · 351 555" })).toHaveAttribute("href", "tel:351555");
    await user.selectOptions(within(drawer).getByLabelText("Estado"), "propuesta");
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Propuesta enviada" })).getByText("Veterinaria Sol")).toBeInTheDocument());
    expect(await within(drawer).findByText("Guardado desde la búsqueda #12")).toBeInTheDocument();

    const saveNote = within(drawer).getByRole("button", { name: "Guardar nota" });
    expect(saveNote).toBeDisabled();
    await user.type(within(drawer).getByLabelText("Nota"), "Le interesa la web");
    await user.click(saveNote);
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ note: "Le interesa la web" });
    expect(await within(drawer).findByText("Nota guardada.")).toBeInTheDocument();

    // quitar
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await user.click(within(drawer).getByRole("button", { name: "Quitar de Mis prospectos" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByText("Veterinaria Sol")).not.toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/prospects/remove")?.body).toEqual({ ids: ["a"] });
  });

  it("si la API no guarda el cambio, la tarjeta vuelve a su columna y avisa", async () => {
    mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL] }),
      "PATCH /api/prospects/a": () => ({ status: 500, json: { detail: "Base bloqueada" } }),
    });
    render(<App />);
    const card = await screen.findByRole("button", { name: "Abrir Veterinaria Sol" });
    dragTo(card, screen.getByRole("region", { name: "Cerrado" }));
    expect(await screen.findByText(/No se pudo mover "Veterinaria Sol": Base bloqueada/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Pendiente" })).getByText("Veterinaria Sol")).toBeInTheDocument();
  });

  it("sin prospectos, explica cómo conseguirlos", async () => {
    mockApi({ ...base, "GET /api/prospects": () => ({ json: [] }) });
    render(<App />);
    expect(await screen.findByText(/Todavía no guardaste prospectos/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver búsquedas" })).toBeInTheDocument();
  });
});
