import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { DeepReport, DeepRun, SectorEstimate, ZonePreview } from "../api";
import { App } from "../App";
import { mockApi } from "../test-utils";
import type { MapZone } from "../search/MapView";

// Leaflet no funciona en jsdom: el mapa se reemplaza por un doble.
vi.mock("../search/MapView", () => ({
  MapView: (p: { zone: MapZone | null; onPick?: (lat: number, lon: number) => void }) => (
    <div data-testid="map" data-center={p.zone?.center?.join(",") ?? ""} data-points={p.zone?.points.length ?? 0}>
      {p.onPick && <button onClick={() => p.onPick!(-31.5, -64.2)}>clic en el mapa</button>}
    </div>
  ),
}));

// ------------------------------------------------------------------ datos de prueba

const ESTIMATE: SectorEstimate = {
  search_points: 7, max_reviews: 750, max_cost_usd: 0.4502, suggested_max_cost_usd: 0.46,
  minutes: { discover: 8, analysis: 20, total: 28 }, integrations: { apify: true, groq: true }, busy: { search: false, deep: null },
};

const ZONE: ZonePreview = {
  center: [-31.4201, -64.1888], shape: "circle", radius_km: 3, bbox: null, points: Array.from({ length: 7 }, (_, i) => [-31.42 + i / 100, -64.18]),
  points_total: 7, categories: 1, searches: 7, label: "",
};

const REPORT: DeepReport = {
  sector: "veterinarias",
  generated_at: "2026-10-13T20:00:00Z",
  coverage: { businesses: 2, reviews: 42, reviews_with_problems: 40, problems: 80, groups: 9, from: "2024-01-01", to: "2026-09-01", recent_reviews: 30 },
  themes: [
    { theme: "trato", title: "Trato y atención", reviews: 25, share_reviews: 0.6, businesses: 2, share_businesses: 1, severe_share: 0, problems: ["personal grosero"], single_mentions: 1 },
    { theme: "precios", title: "Precios y cobros", reviews: 10, share_reviews: 0.24, businesses: 2, share_businesses: 1, severe_share: 0.1, problems: ["cobro excesivo"], single_mentions: 0 },
  ],
  problems: [
    {
      theme: "trato", theme_title: "Trato y atención", problem: "personal grosero", reviews: 20, share_reviews: 0.48,
      businesses: 2, share_businesses: 1, scope: "sector", top_business: { name: "Veterinaria Uno", share: 0.55 },
      gravity_avg: 1.3, severe: 0, recent: 15, last_seen: "2026-09-01", variants: ["trato descortés"],
      quotes: [{ text: "La recepcionista me gritó.", business: "Veterinaria Uno", stars: 1, gravity: 1, date: "2026-09-01", review_id: "r1" }],
    },
    {
      theme: "precios", theme_title: "Precios y cobros", problem: "cobro excesivo", reviews: 8, share_reviews: 0.19,
      businesses: 2, share_businesses: 1, scope: "concentrado", top_business: { name: "Clínica Dos", share: 0.75 },
      gravity_avg: 2.6, severe: 3, recent: 5, last_seen: "2026-08-01", variants: [],
      quotes: [{ text: "Me cobraron 60 mil por una inyección.", business: "Clínica Dos", stars: 1, gravity: 3, date: "2026-08-01", review_id: "r2" }],
    },
  ],
  businesses: [
    { lead_id: "a", name: "Veterinaria Uno", reviews: 30, with_problems: 29, share_with_problems: 0.97, negative_ratio: 0.3, top_problems: ["personal grosero"], themes: { trato: 15 } },
  ],
  run: { cost_usd: 0.31, stopped: false, model: "openai/gpt-oss-120b", classified: 39, failed: 0, tokens: 9000 },
};

const RUN_PARAMS = {
  category: "veterinarias", coord: "-31.4201, -64.1888", radius_km: 3, discover_limit: 60, max_businesses: 25,
  reviews_per_business: 30, max_stars: 3, min_negatives: 3, sector: "veterinarias", max_cost_usd: 0.46, lead_ids: ["a", "b"],
};

function run(status: DeepRun["status"], extra: Partial<DeepRun> = {}): DeepRun {
  return { id: 3, created_at: "2026-10-13T19:50:00Z", finished_at: null, status, params: RUN_PARAMS, progress: null, error: null, cost_usd: 0, ...extra };
}

const base = {
  "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: "openai/gpt-oss-120b" } } }),
  "GET /api/config": () => ({ json: { default_categories: ["veterinarias", "peluquerias"], defaults: {}, limits: {}, website_labels: {} } }),
  "POST /api/zone/preview": () => ({ json: ZONE }),
};

beforeEach(() => {
  window.location.hash = "#/sector/nuevo";
});
afterEach(() => {
  vi.unstubAllGlobals();
});

// ------------------------------------------------------------------ pruebas

describe("análisis del sector", () => {
  it("rubro y zona propios: estimar, confirmar el gasto, relevar, analizar y ver la evidencia", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/sector/deep": [() => ({ json: [] }), () => ({ json: [run("running")] }), () => ({ json: [run("done", { cost_usd: 0.31 })] })],
      "POST /api/sector/deep/estimate": () => ({ json: ESTIMATE }),
      "POST /api/sector/deep": () => ({ status: 202, json: run("running") }),
      "GET /api/sector/deep/3": [
        () => ({ json: run("running", { progress: { stage: "discover", discover: { found: 12, limit: 60, search: { current: 2, total: 7 } } } }) }),
        () => ({ json: run("done", { cost_usd: 0.31, progress: { stage: "done" },
          report: { ...REPORT, discovery: { found: 58, with_reputation: 55, analyzed: 25, left_out_for_budget: 0, skipped: {} } } }) }),
      ],
      "GET /api/sector/deep/3/problem": (_b, url) => ({
        json: { theme: url.searchParams.get("theme"), problem: url.searchParams.get("problem"), quotes: [
          { text: "Me cobraron 60 mil por una inyección.", business: "Clínica Dos", stars: 1, gravity: 3, date: "2026-08-01", review_id: "r2", label: "cobro abusivo" },
          { text: "Precio fuera de lugar.", business: "Veterinaria Uno", stars: 2, gravity: 2, date: "2025-03-01", review_id: "r9", label: "cobro excesivo" },
        ] },
      }),
    });
    render(<App />);

    // 1. no depende de búsquedas: rubro + coordenada + radio
    expect(await screen.findByText(/no depende de tus búsquedas/)).toBeInTheDocument();
    expect(screen.getByText("Completá el rubro y la coordenada para ver el costo.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Rubro"), "veterinarias");
    await user.click(screen.getByRole("button", { name: "clic en el mapa" }));
    expect(screen.getByLabelText("Coordenada central")).toHaveValue("-31.500000, -64.200000");
    expect(await screen.findByText("USD 0,45")).toBeInTheDocument();
    expect(screen.getByText("hasta 750 reseñas")).toBeInTheDocument();
    expect(screen.getByTestId("map")).toHaveAttribute("data-points", "7");
    expect(calls.filter((c) => c.path === "/api/sector/deep/estimate").at(-1)?.body).toEqual({
      category: "veterinarias", coord: "-31.500000, -64.200000", radius_km: 3, discover_limit: 60, max_businesses: 25,
      reviews_per_business: 30, max_stars: 3, min_negatives: 3,
    });

    // 2. el gasto se confirma explícitamente
    const startBtn = screen.getByRole("button", { name: "Iniciar análisis" });
    expect(startBtn).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /Confirmo usar hasta USD 0,46/ }));
    await user.click(startBtn);
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/sector/deep")?.body).toMatchObject({ category: "veterinarias", max_cost_usd: 0.46 });

    // 3. progreso: primero releva los negocios en Maps
    await waitFor(() => expect(window.location.hash).toBe("#/sector/3"));
    expect(await screen.findByText("12 de 60 negocios · búsqueda 2/7", { selector: ".step-detail" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Detener" })).toBeEnabled();

    // 4. informe (llega en la siguiente consulta)
    expect(await screen.findByText("Problemas del sector · Veterinarias", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText(/Se relevaron 58 negocios en Maps y se analizaron los 25 con más reseñas negativas/)).toBeInTheDocument();
    expect(screen.getByText("Personal grosero")).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((c) => c.method === "GET" && c.path === "/api/sector/deep").length).toBe(3));

    // filtros: alcance y tema
    await user.click(screen.getByRole("button", { name: "Concentrado · 1" }));
    expect(screen.queryByText("Personal grosero")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Todos · 2/ }));
    await user.click(screen.getByRole("button", { name: /Trato y atención/ }));
    expect(screen.queryByText("Cobro excesivo")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Quitar filtro Trato y atención" }));

    // evidencia completa
    await user.click(screen.getByRole("button", { name: "Ver evidencia (8)" }));
    const drawer = await screen.findByRole("dialog", { name: "Evidencia: cobro excesivo" });
    expect(await within(drawer).findByText("«Precio fuera de lugar.»")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("no deja iniciar sin claves ni mientras el buscador de Maps está ocupado", async () => {
    const user = userEvent.setup();
    mockApi({
      ...base,
      "GET /api/sector/deep": () => ({ json: [] }),
      "POST /api/sector/deep/estimate": () => ({ json: { ...ESTIMATE, integrations: { apify: false, groq: true }, busy: { search: true, deep: null } } }),
    });
    render(<App />);
    await user.type(await screen.findByLabelText("Rubro"), "veterinarias");
    await user.type(screen.getByLabelText("Coordenada central"), "-31.42, -64.18");
    expect(await screen.findByText("APIFY_TOKEN")).toBeInTheDocument();
    expect(screen.getByText(/Hay una búsqueda de negocios en curso/)).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /Confirmo usar/ }));
    expect(screen.getByRole("button", { name: "Iniciar análisis" })).toBeDisabled();
  });

  it("un análisis detenido muestra el informe parcial", async () => {
    window.location.hash = "#/sector/3";
    mockApi({
      ...base,
      "GET /api/sector/deep": () => ({ json: [run("stopped")] }),
      "GET /api/sector/deep/3": () => ({ json: run("stopped", { report: { ...REPORT, run: { ...REPORT.run, stopped: true } } }) }),
    });
    render(<App />);
    expect(await screen.findByText(/Informe parcial/)).toBeInTheDocument();
    expect(screen.getByText("Personal grosero")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nuevo análisis" })).toBeInTheDocument();
  });
});
