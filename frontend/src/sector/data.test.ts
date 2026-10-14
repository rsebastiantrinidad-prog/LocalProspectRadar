import { describe, expect, it } from "vitest";

import {
  businessStats, EMPTY_FILTERS, heatmap, insights, kpis, monthsAgo, opportunities, slice, topProblems, trend, type Filters,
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
