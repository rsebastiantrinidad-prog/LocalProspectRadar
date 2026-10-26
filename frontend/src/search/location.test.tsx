import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ZonePreview } from "../api";
import { App } from "../App";
import { FakeEventSource, mockApi } from "../test-utils";
import { coordText, locationErrorText } from "./location";

vi.mock("./MapView", () => ({ MapView: () => <div data-testid="map" /> }));

const CONFIG = {
  default_categories: ["veterinarias"],
  defaults: { limit: 50, step_km: 1.2, zoom: 15, radius_km: 2 },
  limits: { max_results: 5000, max_radius_km: 50, min_step_km: 0.3, max_step_km: 5 },
  website_labels: { none: "Sin web", social_media: "Solo redes", aggregator: "Agregador", custom_domain: "Dominio propio" },
};

function previewOf(body: unknown): ZonePreview {
  const { zone } = body as { zone: { coord: string; radius_km: number } };
  const [lat, lon] = zone.coord.split(",").map(Number);
  return { center: [lat, lon], shape: "circle", radius_km: zone.radius_km, bbox: null, points: [[lat, lon]], points_total: 1,
    categories: 1, searches: 1, label: zone.coord };
}

function routes() {
  return mockApi({
    "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
    "GET /api/config": () => ({ json: CONFIG }),
    "GET /api/active": () => ({ json: { active: null } }),
    "POST /api/zone/preview": (body) => ({ json: previewOf(body) }),
  });
}

function stubGeolocation(result: { coords?: { latitude: number; longitude: number; accuracy: number }; code?: number }) {
  const getCurrentPosition = vi.fn((ok: (p: unknown) => void, fail: (e: unknown) => void) =>
    result.coords ? ok({ coords: result.coords }) : fail({ code: result.code }));
  vi.stubGlobal("navigator", { ...navigator, geolocation: { getCurrentPosition } });
  return getCurrentPosition;
}

beforeEach(() => {
  window.location.hash = "#/buscar";
  vi.stubGlobal("EventSource", FakeEventSource);
});
afterEach(() => vi.unstubAllGlobals());

describe("usar mi ubicación", () => {
  it("textos", () => {
    expect(coordText({ lat: -31.42015, lon: -64.188812, accuracyM: 20 })).toBe("-31.420150, -64.188812");
    expect(locationErrorText({ code: 1 })).toMatch(/permiso/);
    expect(locationErrorText({ code: 2 })).toMatch(/No pude saber dónde estás/);
    expect(locationErrorText({ code: 3 })).toMatch(/Tardó demasiado/);
    expect(locationErrorText(new Error("x"))).toMatch(/no puede darme tu ubicación/);
  });

  it("completa la coordenada con donde estás y la zona se arma sola", async () => {
    const user = userEvent.setup();
    const calls = routes();
    const geo = stubGeolocation({ coords: { latitude: -31.4135, longitude: -64.1811, accuracy: 30 } });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "📍 Usar mi ubicación" }));
    expect(geo).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Listo: el centro es donde estás.")).toBeInTheDocument();
    expect(screen.getByLabelText("Coordenada central")).toHaveValue("-31.413500, -64.181100");
    await waitFor(() => expect(calls.some((c) => c.path === "/api/zone/preview"
      && (c.body as { zone: { coord: string } }).zone.coord === "-31.413500, -64.181100")).toBe(true));
  });

  it("avisa si la ubicación es muy aproximada", async () => {
    const user = userEvent.setup();
    routes();
    stubGeolocation({ coords: { latitude: -31.4, longitude: -64.2, accuracy: 1800 } });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "📍 Usar mi ubicación" }));
    expect(await screen.findByText(/aproximada \(±1800 m\)/)).toBeInTheDocument();
  });

  it("si no hay permiso lo explica y no toca la coordenada", async () => {
    const user = userEvent.setup();
    routes();
    stubGeolocation({ code: 1 });
    render(<App />);
    const coord = await screen.findByLabelText("Coordenada central");
    await user.type(coord, "-31.5, -64.3");
    await user.click(screen.getByRole("button", { name: "📍 Usar mi ubicación" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No tengo permiso para ver tu ubicación");
    expect(coord).toHaveValue("-31.5, -64.3");
  });

  it("en un navegador sin geolocalización también lo explica", async () => {
    const user = userEvent.setup();
    routes();
    vi.stubGlobal("navigator", { ...navigator, geolocation: undefined });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "📍 Usar mi ubicación" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no puede darme tu ubicación");
  });
});
