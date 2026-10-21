import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Lead, Search, ZonePreview } from "../api";
import { App } from "../App";
import { FakeEventSource, mockApi } from "../test-utils";
import type { MapMarker, MapZone } from "./MapView";

// Leaflet no funciona en jsdom: el mapa se reemplaza por un doble que muestra lo que recibe y permite
// "hacer clic" en el mapa o en un negocio.
vi.mock("./MapView", () => ({
  MapView: (p: { zone: MapZone | null; markers: MapMarker[]; onPick?: (lat: number, lon: number) => void; onMarkerClick?: (id: string) => void }) => (
    <div data-testid="map" data-center={p.zone?.center?.join(",") ?? ""} data-points={p.zone?.points.length ?? 0} data-markers={p.markers.length}>
      {p.onPick && <button onClick={() => p.onPick!(-31.5, -64.2)}>clic en el mapa</button>}
      {p.markers.map((m) => <button key={m.id} onClick={() => p.onMarkerClick?.(m.id)}>{`pin ${m.title}`}</button>)}
    </div>
  ),
}));

const CONFIG = {
  default_categories: ["veterinarias", "peluquerias", "gimnasios"],
  defaults: { limit: 50, step_km: 1.2, zoom: 15, radius_km: 2 },
  limits: { max_results: 5000, max_radius_km: 50, min_step_km: 0.3, max_step_km: 5 },
  website_labels: { none: "Sin web", social_media: "Solo redes", aggregator: "Agregador", custom_domain: "Dominio propio" },
};

function score(priority: number, quadrant: "ideal" | "mejora", need: number, propensity: number) {
  return { priority, quadrant, need, need_confidence: 0.45, need_reasons: [], propensity, propensity_confidence: 0.6, propensity_reasons: [] };
}

function lead(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "veterinarias", detected_category: "Veterinario", address: "Calle 1", phone: "351 111",
    raw_website: null, website_type: "none", rating: 4.1, reviews_count: 80, latitude: -31.41, longitude: -64.18,
    maps_url: "https://maps.google.com/?cid=1", lead_score: 95, distance_km: 0.4, saved: false, prospect_score: score(88, "ideal", 100, 77),
    reputation: { stars: { 1: 10, 2: 2, 3: 3, 4: 10, 5: 55 }, total: 80, negative_ratio: 0.15, positive_ratio: 0.81, topics: [], reviews: [] },
    ...extra,
  };
}

const SOL = lead("a", "Veterinaria Sol");
const LUNA = lead("b", "Clínica Luna", { website_type: "custom_domain", raw_website: "https://clinicaluna.com.ar", lead_score: 40, reputation: null,
  prospect_score: score(31, "mejora", 12, 80) });

function search(status: Search["status"], extra: Partial<Search> = {}): Search {
  return {
    id: 12, status, started_at: "2026-10-13T21:00:00Z", finished_at: null, categories: ["veterinarias"],
    zone: "2 km alrededor de -31.420100, -64.188800", label: null, results_count: 0, no_web_count: 0,
    params: { lat: -31.4201, lon: -64.1888, radius_km: 2, shape: "circle", limit: 50, step_km: 1.2, zoom: 15 }, ...extra,
  };
}

function preview(body: unknown): ZonePreview {
  const { zone, categories } = body as { zone: { coord: string; radius_km: number }; categories: string[] };
  const [lat, lon] = zone.coord.split(",").map(Number);
  const points: [number, number][] = Array.from({ length: 9 }, (_, i) => [lat + i / 1000, lon]);
  const n = categories.length || CONFIG.default_categories.length;
  return { center: [lat, lon], shape: "circle", radius_km: zone.radius_km, bbox: null, points, points_total: 9, categories: n, searches: 9 * n, label: zone.coord };
}

const base = {
  "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
  "GET /api/config": () => ({ json: CONFIG }),
  "GET /api/active": () => ({ json: { active: null } }),
};

beforeEach(() => {
  window.location.hash = "#/buscar";
  FakeEventSource.instances = [];
  vi.stubGlobal("EventSource", FakeEventSource);
});
afterEach(() => vi.unstubAllGlobals());

describe("buscar negocios", () => {
  it("de la coordenada a los resultados guardados: vista previa, búsqueda en vivo, filtros y guardar", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "POST /api/zone/preview": (body) => ({ json: preview(body) }),
      "POST /api/searches": () => ({ status: 201, json: search("running") }),
      "GET /api/searches/12": [() => ({ json: search("running") }), () => ({ json: search("done", { results_count: 2 }) })],
      "GET /api/searches/12/results": [() => ({ json: [SOL] }), () => ({ json: [SOL, LUNA] })],
      "POST /api/searches/12/save": () => ({ json: { saved: 1 } }),
    });
    render(<App />);

    // 1. coordenada pegada -> vista previa de la zona (siempre un círculo) en el mapa
    const coord = await screen.findByLabelText("Coordenada central");
    expect(screen.queryByText("Forma de la zona")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buscar negocios" })).toBeDisabled();
    await user.type(coord, "-31.4201, -64.1888");
    expect(await screen.findByText("= 27 búsquedas en Maps")).toBeInTheDocument(); // 9 puntos × 3 rubros
    expect(screen.getByText(/Sin rubros elegidos se recorren los 3 rubros/)).toBeInTheDocument();
    expect(screen.getByTestId("map")).toHaveAttribute("data-center", "-31.4201,-64.1888");
    expect(screen.getByTestId("map")).toHaveAttribute("data-points", "9");

    // clic en el mapa = nueva coordenada; rubro elegido = menos búsquedas
    await user.click(screen.getByRole("button", { name: "clic en el mapa" }));
    expect(coord).toHaveValue("-31.500000, -64.200000");
    await user.type(screen.getByLabelText("Rubros"), "veterinarias{Enter}");
    expect(await screen.findByText("= 9 búsquedas en Maps")).toBeInTheDocument();
    const lastPreview = calls.filter((c) => c.path === "/api/zone/preview").at(-1)!.body;
    expect(lastPreview).toEqual({ zone: { mode: "coord", coord: "-31.500000, -64.200000", shape: "circle", radius_km: 2 }, step_km: 1.2, categories: ["veterinarias"] });

    // rango de reseñas: un máximo menor que el mínimo no deja buscar
    await user.type(screen.getByLabelText("Reseñas desde"), "300");
    await user.type(screen.getByLabelText("Reseñas hasta"), "250");
    expect(screen.getByText("El máximo no puede ser menor que el mínimo.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buscar negocios" })).toBeDisabled();
    await user.clear(screen.getByLabelText("Reseñas desde"));
    await user.type(screen.getByLabelText("Reseñas desde"), "60");

    // rango de estrellas, con coma decimal; un máximo menor que el mínimo no deja buscar
    await user.type(screen.getByLabelText("Estrellas desde"), "4,5");
    await user.type(screen.getByLabelText("Estrellas hasta"), "3,5");
    expect(screen.getByText("El máximo de estrellas no puede ser menor que el mínimo.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buscar negocios" })).toBeDisabled();
    await user.clear(screen.getByLabelText("Estrellas desde"));
    await user.type(screen.getByLabelText("Estrellas desde"), "3,5");
    await user.clear(screen.getByLabelText("Estrellas hasta"));
    await user.type(screen.getByLabelText("Estrellas hasta"), "4.5");
    expect(screen.getByLabelText("Estrellas desde")).toHaveValue("3,5");

    // 2. buscar (sin la validación nativa del navegador: con máximo 3 y flechitas de a 10 bloqueaba el envío)
    expect(screen.getByRole("button", { name: "Buscar negocios" }).closest("form")).toHaveAttribute("novalidate");
    await user.click(screen.getByRole("button", { name: "Buscar negocios" }));
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/searches")?.body).toEqual({
      categories: ["veterinarias"], zone: { mode: "coord", coord: "-31.500000, -64.200000", shape: "circle", radius_km: 2 },
      limit: 50, min_reviews: 60, max_reviews: 250, min_rating: 3.5, max_rating: 4.5, step_km: 1.2, zoom: 15, with_reputation: true, show_browser: false,
    });
    // los resultados viven en "Búsquedas": quedan guardados para consultarlos después
    await waitFor(() => expect(window.location.hash).toBe("#/busquedas/12"));
    expect(screen.getByRole("link", { name: /Búsquedas/, current: "page" })).toBeInTheDocument();

    // 3. en vivo: foto inicial (trae lo ya guardado) y negocios que van llegando
    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
    const es = FakeEventSource.instances[0];
    expect(es.url).toBe("/api/searches/12/events");
    act(() => es.emit("snapshot", {
      run_id: 12, status: "running", limit: 50, results: 1, phase: "Buscando «veterinarias» · búsqueda 3/9", problems: 0,
      stopping: false, category: "veterinarias", search: { current: 3, total: 9 }, cards: { current: 0, total: 0 },
      activity: [{ ts: "21:00:05", kind: "result", text: "Veterinaria Sol · score 95 · Sin web" }], finished: false,
    }));
    expect(await screen.findByText("Veterinaria Sol", { selector: ".lead-name" })).toBeInTheDocument();
    expect(screen.getByText("3 de 9")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Detener" })).toBeEnabled();
    act(() => es.emit("result", LUNA));
    expect(screen.getByText("Clínica Luna", { selector: ".lead-name" })).toBeInTheDocument();
    expect(screen.getByTestId("map")).toHaveAttribute("data-markers", "2");

    // 4. termina: deja de estar en vivo y queda la tabla completa
    act(() => es.emit("done", { run_id: 12, status: "done", results: 2 }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Detener" })).not.toBeInTheDocument());
    expect(es.readyState).toBe(FakeEventSource.CLOSED);
    expect(screen.getByRole("heading", { name: "Resultados de la búsqueda" })).toBeInTheDocument();

    // filtros por presencia web
    await user.click(screen.getByRole("button", { name: "Sin web · 1" }));
    expect(screen.queryByText("Clínica Luna", { selector: ".lead-name" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Todos · 2" }));

    // por tipo de prospecto (necesidad × propensión)
    await user.click(screen.getByRole("button", { name: "Venta de mejora · 1" }));
    expect(screen.queryByText("Veterinaria Sol", { selector: ".lead-name" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Venta de mejora · 1" }));

    // orden por columna: por defecto prioridad de mayor a menor; clic en "Negocio" ordena por nombre
    const names = () => [...document.querySelectorAll("tbody .lead-name")].map((n) => n.firstChild?.textContent);
    expect(screen.getByRole("columnheader", { name: /Prioridad/ })).toHaveAttribute("aria-sort", "descending");
    await user.click(screen.getByRole("button", { name: /^Propensión/ }));
    expect(names()).toEqual(["Clínica Luna", "Veterinaria Sol"]);
    await user.click(screen.getByRole("button", { name: /^Prioridad/ }));
    expect(names()).toEqual(["Veterinaria Sol", "Clínica Luna"]);
    await user.click(screen.getByRole("button", { name: /^Negocio/ }));
    expect(names()).toEqual(["Clínica Luna", "Veterinaria Sol"]);
    await user.click(screen.getByRole("button", { name: /^Negocio/ }));
    expect(names()).toEqual(["Veterinaria Sol", "Clínica Luna"]);

    // 5. elegir desde el mapa y guardar en Mis prospectos
    await user.click(screen.getByRole("button", { name: "pin Veterinaria Sol" }));
    expect(screen.getByText("Veterinaria Sol", { selector: ".lead-name" }).closest("tr")).toHaveClass("selected");
    await user.click(screen.getByRole("checkbox", { name: "Marcar Veterinaria Sol" }));
    await user.click(screen.getByRole("button", { name: "Guardar en Mis prospectos (1)" }));
    expect(calls.find((c) => c.path === "/api/searches/12/save")?.body).toEqual({ ids: ["a"], list_id: null, move_existing: false });
    expect(await screen.findByText("1 negocio guardado en Mis prospectos.", { exact: false })).toBeInTheDocument();
    expect(within(screen.getByText("Veterinaria Sol", { selector: ".lead-name" })).getByText("✓ Guardado")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ir a Mis prospectos →" })).toHaveAttribute("href", "#/prospectos");
  }, 15000); // flujo largo de punta a punta: con el equipo cargado puede rozar el timeout por defecto de 5s

  it("muestra por qué no entiende la coordenada y no deja buscar", async () => {
    const user = userEvent.setup();
    mockApi({
      ...base,
      "POST /api/zone/preview": () => ({ status: 422, json: { detail: [{ loc: ["body", "zone"], msg: "Value error, No se reconoce la coordenada: 'hola'" }] } }),
    });
    render(<App />);
    await user.type(await screen.findByLabelText("Coordenada central"), "hola");
    expect(await screen.findByText("No se reconoce la coordenada: 'hola'")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buscar negocios" })).toBeDisabled();
  });
});

describe("búsquedas realizadas", () => {
  it("lista todas las búsquedas guardadas y abre sus resultados", async () => {
    const user = userEvent.setup();
    window.location.hash = "#/busquedas";
    const old = search("done", { id: 5, results_count: 7, no_web_count: 4, zone: "1 km alrededor de -31.400000, -64.200000" });
    mockApi({
      ...base,
      "GET /api/searches": () => ({ json: [search("done", { results_count: 3, no_web_count: 1 }), old] }),
      "GET /api/searches/5": () => ({ json: old }),
      "GET /api/searches/5/results": () => ({ json: [SOL] }),
    });
    render(<App />);
    expect(await screen.findByText("2 búsquedas")).toBeInTheDocument();
    // ordenar por cantidad de negocios (de mayor a menor) y volver
    const firstId = () => within(screen.getAllByRole("row")[1]).getAllByRole("cell")[0].textContent;
    expect(firstId()).toBe("12");
    await user.click(screen.getByRole("button", { name: /^Negocios/ }));
    expect(firstId()).toBe("5");
    await user.click(screen.getByRole("button", { name: /^Negocios/ }));
    expect(firstId()).toBe("12");
    expect(screen.getByText(/10 negocios encontrados en total, 5 sin web propia/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Filtrar búsquedas"), "-31.4000");
    expect(screen.getAllByRole("row")).toHaveLength(2); // encabezado + la búsqueda #5
    await user.click(screen.getByRole("link", { name: old.zone }));
    await waitFor(() => expect(window.location.hash).toBe("#/busquedas/5"));
    expect(await screen.findByText("Búsqueda #5")).toBeInTheDocument();
    expect(await screen.findByText("Veterinaria Sol", { selector: ".lead-name" })).toBeInTheDocument();
  });

  it("se le puede poner un nombre a una búsqueda, desde la lista y desde su ficha", async () => {
    const user = userEvent.setup();
    window.location.hash = "#/busquedas";
    const run = search("done", { id: 5, results_count: 1, zone: "1 km alrededor de -31.400000, -64.200000" });
    let label: string | null = null; // el backend de prueba recuerda el nombre entre llamadas, como el real
    const calls = mockApi({
      ...base,
      "GET /api/searches": () => ({ json: [{ ...run, label }] }),
      "GET /api/searches/5": () => ({ json: { ...run, label } }),
      "GET /api/searches/5/results": () => ({ json: [] }),
      "PATCH /api/searches/5": (body) => { label = (body as { label: string }).label || null; return { json: { ...run, label } }; },
    });
    render(<App />);

    // desde la lista: el lápiz abre un input; Enter guarda y reemplaza la zona por el nombre
    await screen.findByText("1 búsquedas");
    await user.click(screen.getByRole("button", { name: "Nombre de la búsqueda #5: ponerle un nombre" }));
    const listInput = screen.getByLabelText("Nombre de la búsqueda #5");
    await user.clear(listInput);
    await user.type(listInput, "Ferreterías · criterio nuevo{Enter}");
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ label: "Ferreterías · criterio nuevo" });
    expect(await screen.findByRole("link", { name: "Ferreterías · criterio nuevo" })).toBeInTheDocument();
    expect(screen.getByText(run.zone)).toBeInTheDocument(); // la zona original queda como referencia

    // abro la ficha: el título ya viene con el nombre puesto
    await user.click(screen.getByRole("link", { name: "Ferreterías · criterio nuevo" }));
    expect(await screen.findByText("Ferreterías · criterio nuevo")).toBeInTheDocument();
    expect(screen.getByText(/#5 · 1 km alrededor/)).toBeInTheDocument();

    // y se puede volver a vaciar
    await user.click(screen.getByRole("button", { name: "Nombre de la búsqueda: ponerle un nombre" }));
    const titleInput = screen.getByLabelText("Nombre de la búsqueda");
    await user.clear(titleInput);
    await user.type(titleInput, "{Enter}");
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ label: "" });
    expect(await screen.findByText("Búsqueda #5")).toBeInTheDocument();
  });

  it("repetir una búsqueda carga su zona en Buscar negocios (respetando radio 0)", async () => {
    const user = userEvent.setup();
    window.location.hash = "#/busquedas/6";
    const single = search("done", { id: 6, categories: ["veterinarias"], params: { lat: -31.4, lon: -64.2, radius_km: 0, limit: 30, step_km: 0.5, zoom: 15 } });
    mockApi({
      ...base,
      "GET /api/searches/6": () => ({ json: single }),
      "GET /api/searches/6/results": () => ({ json: [{ ...SOL, reputation: null }] }),
      "POST /api/zone/preview": (body) => ({ json: preview(body) }),
    });
    render(<App />);
    expect(await screen.findByText("Búsqueda #6")).toBeInTheDocument();
    expect(await screen.findByText(/Sin datos de reputación/)).toBeInTheDocument();
    expect(screen.getByTestId("map")).toHaveAttribute("data-center", "-31.4,-64.2");

    await user.click(screen.getByRole("button", { name: "Repetir esta búsqueda" }));
    await waitFor(() => expect(window.location.hash).toBe("#/buscar"));
    expect(await screen.findByLabelText("Coordenada central")).toHaveValue("-31.4, -64.2");
    expect(screen.getByLabelText("Radio (km)")).toHaveValue(0);
    expect(screen.getByLabelText("Máximo de negocios")).toHaveValue(30);
    expect(screen.getByText("veterinarias", { selector: ".chip" })).toBeInTheDocument();
  });
});
