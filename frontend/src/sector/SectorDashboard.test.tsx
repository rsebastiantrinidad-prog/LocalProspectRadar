import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { mockApi } from "../test-utils";
import { dashboardFixture } from "./fixtures";

const base = {
  "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
  "GET /api/sector/deep": () => ({ json: [] }),
};

const stat = (label: string) => screen.getByText(label, { selector: ".stat-label" }).parentElement!.querySelector(".stat-value")!;

beforeEach(() => {
  window.location.hash = "#/sector";
});
afterEach(() => vi.unstubAllGlobals());

describe("panel del sector", () => {
  it("cruza todo lo capturado: indicadores, lecturas, filtros desde los gráficos y evidencia", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/sector/dashboard": () => ({ json: dashboardFixture() }),
      "POST /api/sector/evidence": () => ({ json: { quotes: [
        { text: "Llamé cinco veces y nadie atendió.", business: "Negocio v1", sector: "veterinarias", stars: 1, gravity: 2,
          date: "2026-05-02", review_id: "r1", theme: "comunicacion", problem: "no atienden el teléfono", label: "no atienden llamadas", lead_id: "v1" },
      ] } }),
    });
    render(<App />);

    // indicadores y lecturas sobre todo
    expect(await screen.findByRole("tab", { name: "Panel", selected: true })).toBeInTheDocument();
    expect(stat("Negocios analizados")).toHaveTextContent("5");
    expect(stat("Reseñas negativas leídas")).toHaveTextContent("31");
    const readings = screen.getByRole("region", { name: "Lo que dicen los datos" });
    expect(within(readings).getByText(/El dolor más extendido es «no atienden el teléfono»/)).toBeInTheDocument();
    expect(within(readings).getByText(/pesa mucho más en veterinarias/)).toBeInTheDocument();

    // clic en una celda del mapa de calor: filtra rubro y tema, y todo se recalcula
    await user.click(screen.getByRole("button", { name: "Comunicación y disponibilidad en veterinarias: 88%" }));
    expect(screen.getByRole("button", { name: "veterinarias", pressed: true })).toBeInTheDocument();
    expect(screen.getByLabelText("Tema")).toHaveValue("comunicacion");
    expect(stat("Negocios analizados")).toHaveTextContent("3");

    // clic en un dolor: las citas de ese problema en los negocios del recorte
    const pains = screen.getByRole("region", { name: "Dolores más extendidos" });
    await user.click(within(pains).getByRole("button", { name: /No atienden el teléfono/ }));
    const drawer = await screen.findByRole("dialog", { name: "Evidencia: no atienden el teléfono" });
    expect(await within(drawer).findByText("«Llamé cinco veces y nadie atendió.»")).toBeInTheDocument();
    const body = calls.find((c) => c.path === "/api/sector/evidence")!.body as { lead_ids: string[]; theme: string; problem: string };
    expect(body.lead_ids.sort()).toEqual(["v1", "v2", "v3"]);
    expect(body).toMatchObject({ theme: "comunicacion", problem: "no atienden el teléfono", max_stars: 3 });
    await user.keyboard("{Escape}");

    // cada gráfico se puede ver como tabla
    const heat = screen.getByRole("region", { name: "Temas por rubro" });
    await user.click(within(heat).getByRole("button", { name: "Ver tabla" }));
    expect(within(heat).getByRole("columnheader", { name: /veterinarias/ })).toBeInTheDocument();
    // la tabla del gráfico también se ordena, y por el valor (no por el texto "88%")
    await user.click(within(heat).getByRole("button", { name: /veterinarias/ }));
    expect(within(within(heat).getAllByRole("row")[1]).getAllByRole("cell")[0]).toHaveTextContent("Comunicación y disponibilidad");

    // otros filtros y limpiar
    await user.selectOptions(screen.getByLabelText("Presencia web"), "sin");
    expect(stat("Negocios analizados")).toHaveTextContent("2");
    await user.click(screen.getByRole("button", { name: "Limpiar filtros" }));
    expect(stat("Negocios analizados")).toHaveTextContent("5");

    // la tabla de negocios se ordena por columna y abre las quejas de uno
    const table = screen.getByRole("region", { name: "Negocios" });
    await user.click(within(table).getByRole("button", { name: /% quejas/ }));
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("Negocio v1"); // 30% de quejas
    await user.click(within(table).getByText("Negocio p1"));
    expect(await screen.findByRole("dialog", { name: "Evidencia: Negocio p1" })).toBeInTheDocument();
  });

  it("sin análisis todavía, invita a hacer el primero", async () => {
    const user = userEvent.setup();
    mockApi({ ...base, "GET /api/sector/dashboard": () => ({ json: { themes: [], sectors: [], businesses: [], reviews: [] } }) });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Hacer el primer análisis" }));
    await waitFor(() => expect(window.location.hash).toBe("#/sector/nuevo"));
  });
});
