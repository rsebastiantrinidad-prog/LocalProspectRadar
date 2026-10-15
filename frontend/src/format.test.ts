import { describe, expect, it } from "vitest";

import { parseHash } from "./App";
import { date, minutes, pct, seconds, usd } from "./format";

describe("formatos", () => {
  it("porcentajes y plata con coma decimal", () => {
    expect(pct(0.375)).toBe("38%");
    expect(pct(0.375, 1)).toBe("37,5%");
    expect(pct(null)).toBe("—");
    expect(usd(0)).toBe("USD 0");
    expect(usd(0.004)).toBe("menos de USD 0,01");
    expect(usd(0.36)).toBe("USD 0,36");
  });

  it("tiempos legibles", () => {
    expect(minutes(0.4)).toBe("menos de 1 min");
    expect(minutes(16.2)).toBe("~16 min");
    expect(minutes(80)).toBe("~1 h 20 min");
    expect(seconds(42)).toBe("42 s");
    expect(seconds(200)).toBe("3 min 20 s");
    expect(seconds(5400)).toBe("1 h 30 min");
    expect(seconds(3599.9)).toBe("60 min");
    expect(seconds(221_000)).toBe("2 días 13 h");
    expect(seconds(86_400)).toBe("1 día");
  });

  it("una fecha sin hora no cambia de día por la zona horaria", () => {
    expect(date("2026-06-01")).toContain("1");
    expect(date("2026-06-01")).toContain("2026");
    expect(date(null)).toBe("—");
  });
});

describe("rutas", () => {
  it("lee el análisis abierto desde el hash", () => {
    expect(parseHash("")).toEqual({ page: "buscar", runId: null });
    expect(parseHash("#/buscar/7")).toEqual({ page: "buscar", runId: 7 });
    expect(parseHash("#/sector")).toEqual({ page: "sector", runId: null });
    expect(parseHash("#/sector/12")).toEqual({ page: "sector", runId: 12 });
  });
});
