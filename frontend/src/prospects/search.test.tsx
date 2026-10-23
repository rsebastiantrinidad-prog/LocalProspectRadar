import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Lead } from "../api";
import { App } from "../App";
import { mockApi } from "../test-utils";
import { matchesQuery, numberQuery, numbersIn, plain } from "./search";

function prospect(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "ferreterias", detected_category: null, address: "Av. Colón 1678", phone: "0351 555-1234",
    raw_website: null, website_type: "none", rating: 4.2, reviews_count: 50, latitude: -31.4, longitude: -64.2,
    maps_url: "https://maps.google.com/?cid=9", lead_score: 90, distance_km: null, status: "pendiente", note: null,
    status_updated_at: null, reputation: null, list_id: 1, ...extra,
  };
}

describe("buscador de prospectos: lógica", () => {
  it("un número es solo dígitos y separadores, de 3 en adelante", () => {
    expect(numberQuery("1678")).toBe("1678");
    expect(numberQuery(" 351 555-16 ")).toBe("35155516");
    expect(numberQuery("+54 9 (351) 555")).toBe("549351555");
    expect(numberQuery("16")).toBeNull();
    expect(numberQuery("ferretería 25")).toBeNull();
    expect(numberQuery("")).toBeNull();
  });

  it("encuentra los números de un texto, cada uno por separado", () => {
    expect(numbersIn("Su hijo atiende al 351 555 1678 o al (0351) 444-2222, llamar de 9 a 12")).toEqual(
      ["3515551678", "03514442222"]);
    expect(numbersIn("+54 9 351 5551678 / 351-444-2222")).toEqual(["5493515551678", "3514442222"]);
    expect(numbersIn("sin números")).toEqual([]);
    expect(numbersIn(null)).toEqual([]);
  });

  it("sin tildes ni mayúsculas", () => {
    expect(plain("Ferretería ÓPTICA")).toBe("ferreteria optica");
    expect(matchesQuery(prospect("a", "Ferretería Sur"), "ferreteria sur")).toBe(true);
  });

  it("los últimos dígitos encuentran el teléfono sin importar el formato, y el de las notas también", () => {
    const sur = prospect("a", "Ferretería Sur", { phone: "0351 555-1234" });
    const norte = prospect("b", "Ferretería Norte", { phone: "351 111 0000", note: "último",
      notes_text: "último\nMe contestó el dueño desde el +54 9 351 555 1678, dice que lo llame de tarde" });
    expect(matchesQuery(sur, "1234")).toBe(true);
    expect(matchesQuery(sur, "351 555-1234")).toBe(true);
    expect(matchesQuery(sur, "3515551234")).toBe(true);
    expect(matchesQuery(sur, "1678")).toBe(false);
    expect(matchesQuery(norte, "1678")).toBe(true);
    expect(matchesQuery(norte, "555 1678")).toBe(true);
    expect(matchesQuery(norte, "0000")).toBe(true);
  });

  it("la dirección no cuenta en una búsqueda numérica, pero sí en una de texto", () => {
    const sur = prospect("a", "Ferretería Sur", { address: "Av. Colón 1678", phone: "0351 555-1234" });
    expect(matchesQuery(sur, "1678")).toBe(false);
    expect(matchesQuery(sur, "colon 1678")).toBe(true);
  });

  it("dos números pegados en una nota no forman uno falso", () => {
    const p = prospect("a", "X", { phone: null, notes_text: "tel 351 555, 1678 el otro" });
    expect(matchesQuery(p, "5551678")).toBe(false);
    expect(matchesQuery(p, "351 555")).toBe(true);
  });

  it("busca en todas las notas, no solo en la última (y usa la última si no hay texto de todas)", () => {
    const p = prospect("a", "X", { note: "Volver a llamar", notes_text: "Volver a llamar\nPidió presupuesto de estantes" });
    expect(matchesQuery(p, "estantes")).toBe(true);
    expect(matchesQuery(prospect("b", "Y", { note: "Volver a llamar" }), "llamar")).toBe(true);
  });

  it("un nombre con números se sigue encontrando", () => {
    expect(matchesQuery(prospect("a", "Ferretería 2000"), "2000")).toBe(true);
  });
});

describe("buscador de prospectos: pantalla", () => {
  beforeEach(() => { window.location.hash = "#/prospectos"; localStorage.clear(); });
  afterEach(() => vi.unstubAllGlobals());

  it("con 4 dígitos trae solo las tarjetas con ese número, en el teléfono o en las notas", async () => {
    const user = userEvent.setup();
    mockApi({
      "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
      "GET /api/prospect-lists": () => ({ json: [{ id: 1, name: "General", description: null, position: 0, created_at: "2026-10-21T10:00:00Z", count: 3 }] }),
      "GET /api/prospects": () => ({ json: [
        prospect("a", "Ferretería Sur", { phone: "0351 555-1234" }),
        prospect("b", "Ferretería Norte", { phone: "351 111 0000", note: "x", notes_text: "x\nHabla desde el 351 555 1678" }),
        prospect("c", "Bulonera Este", { phone: "351 222 3333" }),
      ] }),
    });
    render(<App />);
    await screen.findByRole("button", { name: "Abrir Ferretería Sur" });
    await user.type(screen.getByRole("textbox", { name: "Buscar prospectos" }), "1678");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Abrir Ferretería Sur" })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Abrir Ferretería Norte" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Abrir Bulonera Este" })).not.toBeInTheDocument();
    expect(screen.getByText("1 de 3 prospectos")).toBeInTheDocument();
  });
});
