import { describe, expect, it } from "vitest";

import type { SectorContext } from "../api";
import {
  businessStats, compositions, EMPTY_FILTERS, heatmap, insights, kpis, monthsAgo, opportunities, periodEnd, publicInsights,
  sectorCenters, slice, topProblems, trend, type Filters,
} from "./data";
import { dashboardFixture } from "./fixtures";

const NOW = new Date(2026, 9, 14); // 14 de octubre de 2026
const data = dashboardFixture();
const cut = (f: Partial<Filters> = {}) => slice(data, { ...EMPTY_FILTERS, ...f }, NOW);

describe("panel del sector: cálculos", () => {
  it("los filtros recortan negocios y reseñas", () => {
    expect(cut().reviews).toHaveLength(31);
    expect(cut({ sectors: ["veterinarias"] }).businesses.map((b) => b.id).sort()).toEqual(["v1", "v2", "v3"]);
    expect(cut({ web: "sin" }).businesses.map((b) => b.id).sort()).toEqual(["p1", "v1", "v2"]); // sin web, solo redes
    expect(cut({ web: "con" }).businesses.map((b) => b.id)).toEqual(["v3"]); // "sin dato" no entra en ninguno
    expect(cut({ stars: [3] }).reviews).toHaveLength(1);
    expect(cut({ period: "12m" }).reviews.every((r) => r.month! >= monthsAgo(12, NOW))).toBe(true);
    expect(cut({ minGravity: 3 }).reviews.filter((r) => r.problems.length)).toHaveLength(2);
  });

  it("indicadores sobre el recorte", () => {
    const k = kpis(cut({ sectors: ["veterinarias"] }));
    expect(k).toMatchObject({ businesses: 3, reviews: 17 });
    expect(k.solvable).toBeCloseTo(15 / 17);
    expect(k.unanswered).toBeCloseTo(16 / 17);
    expect(k.severe).toBeCloseTo(2 / 17);
  });

  it("el mapa de calor cruza temas por rubro", () => {
    const hm = heatmap(cut(), data.themes);
    expect(hm.sectors).toEqual(["peluquerias", "veterinarias"]);
    const comm = hm.rows.find((r) => r.theme === "comunicacion")!;
    expect(comm.cells.find((c) => c.sector === "veterinarias")!.value).toBeCloseTo(15 / 17);
    expect(comm.cells.find((c) => c.sector === "peluquerias")!.value).toBe(0);
    expect(hm.rows.some((r) => r.theme === "otro")).toBe(false);
  });

  it("los dolores se ordenan por cuántos negocios los sufren y los casos sueltos no cuentan", () => {
    const top = topProblems(cut(), null);
    expect(top[0]).toMatchObject({ problem: "no atienden el teléfono", businesses: 3, reviews: 15 });
    expect(top[0].share).toBeCloseTo(3 / 5);
    expect(top.find((p) => p.problem === "cobro extra sin aviso")).toBeUndefined();
    expect(topProblems(cut(), "calidad").map((p) => p.problem)).toEqual(["corte mal hecho"]);
  });

  it("de los dolores a las soluciones, con los negocios sin web propia", () => {
    const opp = opportunities(cut());
    const atencion = opp.find((o) => o.key === "atencion")!;
    expect(atencion).toMatchObject({ businesses: 3, noSite: 2, reviews: 15 });
    expect(opp.find((o) => o.key === "operacion")!.solvable).toBe(false);
  });

  it("negocios: % de dolores resolubles y dolor principal", () => {
    const v1 = businessStats(cut()).find((b) => b.business.id === "v1")!;
    expect(v1.reviews).toBe(7);
    expect(v1.solvable).toBeCloseTo(5 / 7);
    expect(v1.topProblem).toBe("no atienden el teléfono");
  });

  it("la evolución muestra los últimos 2 años con datos y agrupa por mes en períodos cortos", () => {
    // las 2 reseñas de 2024 quedan fuera de los últimos 2 años con datos: no aplastan el gráfico
    const capped = trend(cut(), null);
    expect(capped.capped).toBe(true);
    expect(capped.buckets[0].key).toBe("2025-10");
    expect(capped.buckets.reduce((n, b) => n + b.total, 0)).toBe(29);
    const short = trend(cut({ sectors: ["veterinarias"], period: "12m" }), null);
    expect(short.unit).toBe("mes");
    expect(short.buckets.map((b) => b.key)).toEqual(["2026-01", "2026-02", "2026-03", "2026-04", "2026-05"]);
    expect(short.buckets.every((b) => b.total === 3 && b.hits === 3)).toBe(true);
  });

  it("el último período queda marcado «en curso» si los datos se bajaron antes de que terminara", () => {
    expect(periodEnd("2026 T4")).toBe("2026-12-31");
    expect(periodEnd("2024-02")).toBe("2024-02-29");
    // veterinarias: relevadas el 20 de mayo, así que mayo tiene solo 20 días de reseñas
    const vets = trend(cut({ sectors: ["veterinarias"], period: "12m" }), null);
    expect(vets.asOf).toBe("2026-05-20");
    expect(vets.buckets.map((b) => b.partial)).toEqual([false, false, false, false, true]);
    // todo junto: manda la descarga más reciente
    const all = trend(cut(), null);
    expect(all.buckets.at(-1)).toMatchObject({ key: "2026-05", partial: true });
    expect(all.buckets.filter((b) => b.partial)).toHaveLength(1);
    // peluquerías: relevadas en enero, diciembre ya había terminado
    expect(trend(cut({ sectors: ["peluquerias"] }), null).buckets.some((b) => b.partial)).toBe(false);
  });

  it("composición para los gráficos circulares: cada reseña o negocio cae en una sola parte", () => {
    const c = compositions(cut());
    const values = (parts: { value: number }[]) => parts.map((p) => p.value);
    expect(values(c.solvable)).toEqual([16, 14, 1]); // resolubles / solo trato o calidad / sin problema concreto
    expect(values(c.stars)).toEqual([17, 13, 1]);
    expect(values(c.gravity)).toEqual([0, 28, 2]); // la queja más grave de cada reseña con problemas
    expect(values(c.web)).toEqual([2, 1, 1, 1]); // sin web / redes o agregador / propia / sin dato
  });

  it("cada rubro se ubica en el centro de sus negocios con coordenadas", () => {
    expect(sectorCenters(data.businesses)).toEqual([
      { sector: "peluquerias", lat: -31.41, lon: -64.19 },
      { sector: "veterinarias", lat: expect.closeTo(-31.41), lon: expect.closeTo(-64.19) },
    ]);
  });

  it("lecturas con datos públicos: precios del rubro contra la inflación y tamaño del mercado", () => {
    const contexts: SectorContext[] = [
      { sector: "veterinarias", zone: null, rubro: null,
        precios: { region: "Región Pampeana", chapter: "Recreación y cultura", last_month: "2026-09", yoy: 0.4, yoy_general: 0.33,
          mom: 0.02, mom_general: 0.02, series: [] },
        mercado: { department: "Capital", province: "Córdoba", year: 2022, prev_year: 2021, rubro: "Veterinarias", guessed: false,
          activities: [], establishments: 82, prev_establishments: 67, employment: 197, employees_per_establishment: 2.4 } },
      { sector: "peluquerias", zone: null, rubro: null, precios: { region: "Región Pampeana", chapter: "Bienes y servicios varios",
        last_month: "2026-09", yoy: 0.335, yoy_general: 0.33, mom: null, mom_general: null, series: [] }, mercado: { error: "sin datos" } },
      { sector: "gomerias", zone: null, rubro: null, mercado: { error: "no está en el recorte" } },
    ];
    const text = publicInsights(cut(), contexts).map((i) => i.text);
    expect(text).toEqual([
      "Veterinarias: según el INDEC, recreación y cultura subió 40% en el último año (Región Pampeana), 7 puntos por encima de la inflación general (33%). 0% de sus reseñas negativas se quejan de precios o cobros.",
      "Veterinarias: en Capital hay 82 locales del rubro con empleados registrados en 2022 (+15 contra 2021), con 2,4 empleados en promedio. Analizaste 3.",
      "Peluquerias: según el INDEC, bienes y servicios varios subió 34% en el último año (Región Pampeana), en línea con la inflación general (33%). 7% de sus reseñas negativas se quejan de precios o cobros.",
    ]);
    expect(publicInsights(cut({ sectors: ["peluquerias"] }), contexts)).toHaveLength(1);
  });

  it("lecturas automáticas: dolor principal, cruce entre rubros, prospectos y muestra chica", () => {
    const text = insights(cut(), data.themes, EMPTY_FILTERS).map((i) => i.text).join("\n");
    expect(text).toContain("«no atienden el teléfono»: aparece en 3 de 5 negocios");
    expect(text).toMatch(/Comunicación y disponibilidad pesa mucho más en veterinarias \(88% de las quejas\) que en peluquerias \(0%\)/);
    expect(text).toMatch(/3 negocios sin web propia tienen quejas de atención, turnos o precios/);
    expect(text).toMatch(/no tienen respuesta del dueño/);
    expect(text).not.toMatch(/Muestra chica/);
    const small = insights(cut({ sectors: ["peluquerias"] }), data.themes, EMPTY_FILTERS).map((i) => i.text).join(" | ");
    expect(small).toMatch(/Muestra chica: 14 reseñas negativas/);
    expect(insights(cut({ stars: [3], sectors: ["veterinarias"] }), data.themes, EMPTY_FILTERS)).toEqual([]);
  });
});
