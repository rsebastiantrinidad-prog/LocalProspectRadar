import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Lead, ProspectList } from "../api";
import { App } from "../App";
import { ResultsTable } from "../search/ResultsTable";
import { mockApi } from "../test-utils";

function prospect(id: string, name: string, list_id: number, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "ferreterias", detected_category: "Ferretería", address: "Calle 1", phone: "351 555",
    raw_website: null, website_type: "none", rating: 4.2, reviews_count: 50, latitude: -31.4, longitude: -64.2,
    maps_url: "https://maps.google.com/?cid=9", lead_score: 90, distance_km: null, status: "pendiente", note: null,
    status_updated_at: null, reputation: null, list_id, ...extra,
  };
}

function list(id: number, name: string, count: number, description: string | null = null): ProspectList {
  return { id, name, description, position: id, created_at: "2026-10-21T10:00:00Z", count };
}

const base = {
  "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
};

function goTo(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

beforeEach(() => {
  window.location.hash = "#/prospectos";
  localStorage.clear();
});
afterEach(() => vi.unstubAllGlobals());

describe("listas de Mis prospectos", () => {
  it("solapas: Todas y cada lista con su cantidad; una lista muestra solo los suyos", async () => {
    mockApi({
      ...base,
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", 1), list(2, "Córdoba Norte", 2, "Ferreterías de barrio")] }),
      "GET /api/prospects": () => ({ json: [
        prospect("a", "Ferretería Sur", 1), prospect("b", "Ferretería Norte", 2), prospect("c", "Bulonera Norte", 2),
      ] }),
    });
    render(<App />);
    const tabs = await screen.findByRole("tablist", { name: "Listas de prospectos" });
    expect(within(tabs).getAllByRole("tab").map((t) => t.textContent)).toEqual(["Todas · 3", "General · 1", "Córdoba Norte · 2"]);
    expect(within(tabs).getByRole("tab", { name: "Todas · 3" })).toHaveAttribute("aria-selected", "true");
    // en "Todas", cada tarjeta dice de qué lista es
    const sur = await screen.findByRole("button", { name: "Abrir Ferretería Sur" });
    expect(within(sur).getByText("General")).toBeInTheDocument();

    goTo("#/prospectos/2");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Abrir Ferretería Sur" })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Abrir Ferretería Norte" })).toBeInTheDocument();
    expect(within(screen.getByRole("button", { name: "Abrir Ferretería Norte" })).queryByText("Córdoba Norte")).not.toBeInTheDocument();
    expect(screen.getByText("Ferreterías de barrio")).toBeInTheDocument();
    expect(screen.getByText("2 de 2 prospectos")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Exportar a Excel" })).toHaveAttribute("href", "/api/prospects/export?format=xlsx&list_id=2");
    expect(localStorage.getItem("lpr.lastList")).toBe("2"); // se propone al guardar
  });

  it("crear una lista, editarla y borrarla pasando sus prospectos a otra", async () => {
    const user = userEvent.setup();
    let lists = [list(1, "General", 1)];
    const calls = mockApi({
      ...base,
      "GET /api/prospect-lists": () => ({ json: lists }),
      "GET /api/prospects": () => ({ json: [prospect("a", "Ferretería Sur", 1)] }),
      "POST /api/prospect-lists": (body) => {
        const b = body as { name: string; description: string };
        lists = [...lists, list(3, b.name, 0, b.description || null)];
        return { status: 201, json: lists[1] };
      },
      "PATCH /api/prospect-lists/3": (body) => {
        lists = [lists[0], { ...lists[1], ...(body as object) }];
        return { json: lists[1] };
      },
      "DELETE /api/prospect-lists/3": (_body, url) => {
        lists = [lists[0]];
        return { json: { moved: 0, deleted: 0, move_to: url.searchParams.get("move_to") } };
      },
    });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "＋ Nueva lista" }));
    const create = screen.getByRole("dialog", { name: "Nueva lista" });
    expect(within(create).getByRole("button", { name: "Crear lista" })).toBeDisabled();
    await user.type(within(create).getByLabelText("Nombre"), "Estudios jurídicos");
    await user.type(within(create).getByLabelText(/Descripción/), "Tribunales y centro");
    await user.click(within(create).getByRole("button", { name: "Crear lista" }));
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/prospect-lists")?.body)
      .toEqual({ name: "Estudios jurídicos", description: "Tribunales y centro" });
    await waitFor(() => expect(window.location.hash).toBe("#/prospectos/3"));
    expect(await screen.findByText(/La lista «Estudios jurídicos» está vacía/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Editar lista" }));
    const edit = screen.getByRole("dialog", { name: "Editar lista" });
    await user.clear(within(edit).getByLabelText("Nombre"));
    await user.type(within(edit).getByLabelText("Nombre"), "Abogados");
    await user.click(within(edit).getByRole("button", { name: "Guardar cambios" }));
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ name: "Abogados", description: "Tribunales y centro" });
    expect(await screen.findByRole("tab", { name: "Abogados · 0" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Editar lista" }));
    await user.click(within(screen.getByRole("dialog", { name: "Editar lista" })).getByRole("button", { name: "Borrar lista…" }));
    const remove = screen.getByRole("dialog", { name: "Borrar la lista Abogados" });
    expect(within(remove).getByText("La lista está vacía.")).toBeInTheDocument();
    await user.click(within(remove).getByRole("button", { name: "Borrar lista" }));
    await waitFor(() => expect(window.location.hash).toBe("#/prospectos"));
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/prospect-lists/3")).toBe(true);
    await waitFor(() => expect(screen.queryByRole("tab", { name: /Abogados/ })).not.toBeInTheDocument());
  });

  it("borrar una lista con prospectos pide a dónde pasan, o confirmar que se borran", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", 0), list(2, "Norte", 2)] }),
      "GET /api/prospects": () => ({ json: [prospect("b", "Ferretería Norte", 2), prospect("c", "Bulonera Norte", 2)] }),
      "DELETE /api/prospect-lists/2": () => ({ json: { moved: 2, deleted: 0 } }),
    });
    window.location.hash = "#/prospectos/2";
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Editar lista" }));
    await user.click(screen.getByRole("button", { name: "Borrar lista…" }));
    const remove = screen.getByRole("dialog", { name: "Borrar la lista Norte" });
    expect(within(remove).getByText(/Tiene 2 prospectos/)).toBeInTheDocument();
    // borrarlos exige confirmar
    await user.click(within(remove).getByRole("radio", { name: "Borrarlos junto con la lista" }));
    expect(within(remove).getByRole("button", { name: "Borrar lista" })).toBeDisabled();
    await user.click(within(remove).getByRole("checkbox"));
    expect(within(remove).getByRole("button", { name: "Borrar lista" })).toBeEnabled();
    // mejor pasarlos a General
    await user.click(within(remove).getByRole("radio", { name: /Pasarlos a/ }));
    expect(within(remove).getByLabelText("Lista de destino")).toHaveValue("1");
    await user.click(within(remove).getByRole("button", { name: "Borrar lista" }));
    await waitFor(() => expect(window.location.hash).toBe("#/prospectos/1"));
    const del = calls.find((c) => c.method === "DELETE");
    expect(del?.path).toBe("/api/prospect-lists/2");
  });

  it("desde la ficha se mueve un prospecto a otra lista", async () => {
    const user = userEvent.setup();
    const moved = prospect("a", "Ferretería Sur", 2, { list_name: "Norte" });
    const calls = mockApi({
      ...base,
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", 1), list(2, "Norte", 0)] }),
      "GET /api/prospects": () => ({ json: [prospect("a", "Ferretería Sur", 1)] }),
      "GET /api/prospects/a/notes": () => ({ json: [] }),
      "GET /api/prospects/a/events": () => ({ json: [] }),
      "POST /api/prospects/move": () => ({ json: { moved: 1 } }),
      "GET /api/prospects/a": () => ({ json: moved }),
    });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Abrir Ferretería Sur" }));
    const drawer = await screen.findByRole("dialog", { name: "Prospecto: Ferretería Sur" });
    await user.selectOptions(within(drawer).getByLabelText("Lista"), "2");
    expect(calls.find((c) => c.path === "/api/prospects/move")?.body).toEqual({ ids: ["a"], list_id: 2 });
    await waitFor(() => expect(within(drawer).getByLabelText("Lista")).toHaveValue("2"));
  });
});

describe("agregar un prospecto puntual en una lista", () => {
  it("se agrega en la solapa abierta; si ya estaba en otra lista, pregunta antes de moverlo", async () => {
    const user = userEvent.setup();
    const existing = prospect("x", "Estudio Pérez", 1, { list_name: "General" });
    const calls = mockApi({
      ...base,
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", 1), list(2, "Abogados", 0)] }),
      "GET /api/prospects": () => ({ json: [existing] }),
      "POST /api/prospects/import": () => ({ status: 201, json: existing }),
      "POST /api/prospects/move": () => ({ json: { moved: 1 } }),
      "GET /api/prospects/x": () => ({ json: { ...existing, list_id: 2, list_name: "Abogados" } }),
      "GET /api/prospects/x/notes": () => ({ json: [] }),
      "GET /api/prospects/x/events": () => ({ json: [] }),
    });
    window.location.hash = "#/prospectos/2";
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Agregar prospecto" }));
    const dialog = screen.getByRole("dialog", { name: "Agregar prospecto" });
    await waitFor(() => expect(within(dialog).getByLabelText("Guardar en")).toHaveValue("2")); // la solapa abierta
    await user.type(within(dialog).getByLabelText("Link de Maps"), "https://maps.app.goo.gl/perez");
    await user.click(within(dialog).getByRole("button", { name: "Agregar" }));
    expect(calls.find((c) => c.path === "/api/prospects/import")?.body)
      .toEqual({ url: "https://maps.app.goo.gl/perez", list_id: 2, move_existing: false });
    expect(await within(dialog).findByText(/ya estaba en «General»/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Moverlo a «Abogados»" }));
    expect(calls.find((c) => c.path === "/api/prospects/move")?.body).toEqual({ ids: ["x"], list_id: 2 });
    expect(await screen.findByRole("dialog", { name: "Prospecto: Estudio Pérez" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Agregar prospecto" })).not.toBeInTheDocument();
  });
});

describe("guardar resultados en una lista", () => {
  const SOL = prospect("a", "Veterinaria Sol", 0, { saved: false, list_id: null });
  const LUNA = prospect("b", "Clínica Luna", 0, { saved: true, saved_list_id: 1, list_id: null });

  it("se elige la lista; los que ya estaban en otra no se mudan sin preguntar", async () => {
    const user = userEvent.setup();
    localStorage.setItem("lpr.lastList", "2");
    const calls = mockApi({
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", 1), list(2, "Norte", 0)] }),
      "POST /api/searches/7/save": () => ({ json: {
        saved: 2, list_id: 2, new: 1, moved: 0,
        elsewhere: [{ id: "b", name: "Clínica Luna", list_id: 1, list_name: "General" }],
      } }),
      "POST /api/prospects/move": () => ({ json: { moved: 1 } }),
    });
    const onSaved = vi.fn();
    render(<ResultsTable runId={7} leads={[SOL, LUNA]} live={false} selectedId={null} onSelect={() => undefined} onSaved={onSaved} />);
    // propone la última lista usada; el que ya está guardado dice dónde
    const picker = await screen.findByLabelText("Lista donde guardar");
    await waitFor(() => expect(picker).toHaveValue("2"));
    expect(screen.getByText("✓ En «General»")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Marcar Veterinaria Sol" }));
    await user.click(screen.getByRole("checkbox", { name: "Marcar Clínica Luna" }));
    await user.click(screen.getByRole("button", { name: "Guardar en Mis prospectos (2)" }));
    expect(calls.find((c) => c.path === "/api/searches/7/save")?.body).toEqual({ ids: ["a", "b"], list_id: 2, move_existing: false });
    expect(await screen.findByText(/1 negocio guardado en Mis prospectos, en «Norte»/)).toBeInTheDocument();
    expect(onSaved).toHaveBeenCalledWith(["a"], 2);
    expect(screen.getByText(/Clínica Luna ya estaba en «General»/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Moverlo a «Norte»" }));
    expect(calls.find((c) => c.path === "/api/prospects/move")?.body).toEqual({ ids: ["b"], list_id: 2 });
    await waitFor(() => expect(onSaved).toHaveBeenLastCalledWith(["b"], 2));
    expect(screen.queryByText(/ya estaba en «General»/)).not.toBeInTheDocument();
  });
});
