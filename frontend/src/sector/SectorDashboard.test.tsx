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
  localStorage.clear();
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
    await user.selectOptions(screen.getByRole("combobox", { name: "Presencia web" }), "sin");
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

  it("gráficos circulares, período en curso, guardar negocios en Mis prospectos y cruzar con datos públicos", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/sector/dashboard": () => ({ json: dashboardFixture() }),
      "POST /api/sector/prospects": () => ({ json: { saved: 2, new: 2, missing: [] } }),
      "POST /api/sector/context": () => ({ json: {
        sources: { precios: { title: "Precios del rubro", publisher: "INDEC · IPC por región y capítulo", url: "https://datos.gob.ar", note: "nota" } },
        sectors: [
          { sector: "peluquerias", zone: { provincia: "Córdoba", departamento: "Capital", municipio: "Córdoba", region: "Región Pampeana" },
            rubro: { label: "Peluquerías y barberías", ipc_chapter: "Bienes y servicios varios" }, precios: { error: "El INDEC no tiene la serie" } },
          { sector: "veterinarias", zone: { provincia: "Córdoba", departamento: "Capital", municipio: "Córdoba", region: "Región Pampeana" },
            rubro: { label: "Veterinarias", ipc_chapter: "Recreación y cultura" },
            precios: { region: "Región Pampeana", chapter: "Recreación y cultura", last_month: "2026-09", yoy: 0.4, yoy_general: 0.33,
              mom: 0.02, mom_general: 0.02, series: [["2024-10", 100, 100], ["2025-09", 130, 125], ["2026-09", 182, 166]] } },
        ],
      } }),
    });
    render(<App />);
    await screen.findByRole("tab", { name: "Panel", selected: true });

    // gráficos circulares: partes de un todo, con su tabla, y las estrellas filtran
    const solvable = screen.getByRole("region", { name: "¿Se resuelve con tecnología?" });
    expect(within(solvable).getByText("Con dolores resolubles").parentElement).toHaveTextContent("Con dolores resolubles1652%");
    const web = screen.getByRole("region", { name: "Presencia web" });
    await user.click(within(web).getByRole("button", { name: "Ver tabla" }));
    expect(within(web).getAllByRole("row")[1]).toHaveTextContent("Sin web240%");
    await user.click(within(screen.getByRole("region", { name: "Estrellas" })).getByRole("button", { name: "3★: 1" }));
    expect(stat("Reseñas negativas leídas")).toHaveTextContent("1");
    expect(screen.getByRole("button", { name: "3★", pressed: true })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Limpiar filtros" }));

    // el último mes se relevó a medias: se avisa en vez de mostrar una caída falsa
    const trendCard = screen.getByRole("region", { name: "Evolución" });
    expect(within(trendCard).getByText(/2026-05 está en curso: los datos llegan hasta el/)).toBeInTheDocument();

    // marcar negocios y guardarlos en Mis prospectos
    const table = screen.getByRole("region", { name: "Negocios" });
    const save = within(table).getByRole("button", { name: /Guardar en Mis prospectos/ });
    expect(save).toBeDisabled();
    await user.click(within(table).getByRole("checkbox", { name: "Marcar Negocio v1" }));
    await user.click(within(table).getByRole("checkbox", { name: "Marcar Negocio p1" }));
    expect(within(table).queryByRole("dialog")).toBeNull(); // marcar no abre las citas
    await user.click(within(table).getByRole("button", { name: "Guardar en Mis prospectos (2)" }));
    expect(await within(table).findByText(/2 negocios guardados en Mis prospectos/)).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "Ver Mis prospectos" })).toHaveAttribute("href", "#/prospectos");
    expect((calls.find((c) => c.path === "/api/sector/prospects")!.body as { lead_ids: string[] }).lead_ids.sort()).toEqual(["p1", "v1"]);
    expect(within(table).getAllByText("✓ En prospectos")).toHaveLength(2);
    expect(within(table).getByRole("checkbox", { name: "Marcar Negocio v1" })).toBeDisabled();

    // datos públicos: se piden al marcar el check, una vez por rubro, y suman lecturas
    expect(calls.some((c) => c.path === "/api/sector/context")).toBe(false);
    await user.click(screen.getByRole("checkbox", { name: "Precios del rubro (INDEC)" }));
    const pub = await screen.findByRole("region", { name: "Datos públicos del rubro" });
    const vets = await within(pub).findByRole("article", { name: "Datos públicos: veterinarias" });
    expect(within(vets).getByText("+40%")).toBeInTheDocument();
    expect(within(pub).getByText(/El INDEC no tiene la serie/)).toBeInTheDocument();
    const body = calls.find((c) => c.path === "/api/sector/context")!.body as { sources: string[]; sectors: { sector: string }[] };
    expect(body.sources).toEqual(["precios"]);
    expect(body.sectors.map((x) => x.sector)).toEqual(["peluquerias", "veterinarias"]);
    const readings = screen.getByRole("region", { name: "Lo que dicen los datos" });
    expect(within(readings).getByText(/según el INDEC, recreación y cultura subió 40%/)).toBeInTheDocument();
    expect(localStorage.getItem("lpr.sector.public")).toBe(JSON.stringify(["precios"]));
    // filtrar no vuelve a pedir los datos públicos
    await user.click(screen.getByRole("button", { name: "veterinarias", pressed: false }));
    expect(calls.filter((c) => c.path === "/api/sector/context")).toHaveLength(1);
    expect(within(pub).queryByRole("article", { name: "Datos públicos: peluquerias" })).toBeNull();
  });

  it("sin análisis todavía, invita a hacer el primero", async () => {
    const user = userEvent.setup();
    mockApi({ ...base, "GET /api/sector/dashboard": () => ({ json: { themes: [], sectors: [], businesses: [], reviews: [] } }) });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Hacer el primer análisis" }));
    await waitFor(() => expect(window.location.hash).toBe("#/sector/nuevo"));
  });
});
