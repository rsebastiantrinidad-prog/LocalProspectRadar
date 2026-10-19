import { describe, expect, it } from "vitest";

import type { Lead } from "../api";
import { addDays, dayText, followUpText } from "./followup";
import { displayName, ratingText, rubro, suggestedMessage, whatsappNumber, whatsappUrl } from "./message";

function lead(extra: Partial<Lead> = {}): Lead {
  return {
    id: "a", name: "Ferretería Shop", query_category: "ferreterias", detected_category: "Ferretería", address: null,
    phone: "0351 422-1234", raw_website: null, website_type: "none", rating: 4.2, reviews_count: 219,
    latitude: null, longitude: null, maps_url: null, lead_score: 90, distance_km: null, ...extra,
  };
}

describe("mensaje sugerido", () => {
  it("usa el nombre, el rubro de Maps y el rating exactos del negocio", () => {
    const text = suggestedMessage(lead(), { name: "Sebastián", company: "Driven By People" });
    expect(text).toContain("Soy Sebastián, de Driven By People.");
    expect(text).toContain("Estuve viendo la ficha de Ferretería Shop en Google Maps (Ferretería, ★ 4,2 con 219 reseñas).");
    expect(text).toContain("no tienen página web");
  });

  it("formatea el rating y las reseñas como Maps (coma decimal, punto de miles)", () => {
    expect(ratingText(lead({ rating: 4, reviews_count: 1139 }))).toBe("★ 4,0 con 1.139 reseñas");
    expect(ratingText(lead({ rating: 5, reviews_count: 1 }))).toBe("★ 5,0 con 1 reseña");
    expect(ratingText(lead({ rating: null, reviews_count: 0 }))).toBeNull();
  });

  it("sin reseñas no inventa un rating ni elogia", () => {
    const text = suggestedMessage(lead({ rating: null, reviews_count: 0 }));
    expect(text).toContain("en Google Maps (Ferretería).");
    expect(text).not.toContain("★");
    expect(text).not.toContain("reputación");
  });

  it("si no se leyó el rubro de Maps usa el rubro buscado", () => {
    expect(rubro(lead({ detected_category: null }))).toBe("Ferreterias");
  });

  it("el gancho cambia según su presencia web y nombra la red que usa", () => {
    expect(suggestedMessage(lead({ website_type: "social_media", raw_website: "https://instagram.com/x" })))
      .toContain("se manejan por Instagram");
    expect(suggestedMessage(lead({ website_type: "aggregator" }))).toContain("dependen de una plataforma");
    expect(suggestedMessage(lead({ website_type: "custom_domain", raw_website: "https://x.com.ar" }))).toContain("ya tienen su página web");
  });

  it("menciona los horarios solo si se sabe que faltan en la ficha", () => {
    const profile = { hours: false, about: true, booking: false, order: false, menu: false };
    expect(suggestedMessage(lead({ maps_profile: profile }))).toContain("no figuran los horarios");
    expect(suggestedMessage(lead({ maps_profile: { ...profile, hours: true } }))).not.toContain("no figuran los horarios");
    expect(suggestedMessage(lead({ maps_profile: null }))).not.toContain("no figuran los horarios");
  });

  it("elogia solo con buena reputación de verdad", () => {
    expect(suggestedMessage(lead({ rating: 4.7, reviews_count: 300 }))).toContain("Muy buena reputación");
    expect(suggestedMessage(lead({ rating: 3.6, reviews_count: 300 }))).not.toContain("reputación");
  });

  it("los nombres en mayúsculas se leen normales y las siglas quedan", () => {
    expect(displayName("FERRETERIA SAN LORENZO")).toBe("Ferreteria San Lorenzo");
    expect(displayName("BARBERIA POPULAR (BP)")).toBe("Barberia Popular (BP)");
    expect(displayName("CASA DE LA CERVEZA")).toBe("Casa de la Cerveza");
    expect(displayName("Pranzo e cafe")).toBe("Pranzo e cafe");
  });
});

describe("WhatsApp", () => {
  it("convierte celulares argentinos al formato internacional", () => {
    expect(whatsappNumber(lead({ phone: "0351 15-555-1234" }))).toBe("5493515551234");
    expect(whatsappNumber(lead({ phone: "011 15-1234-5678" }))).toBe("5491112345678");
    expect(whatsappNumber(lead({ phone: "03543 15-123456" }))).toBe("5493543123456");
    expect(whatsappNumber(lead({ phone: "+54 9 351 555-1234" }))).toBe("5493515551234");
  });

  it("usa el número del enlace de WhatsApp de la ficha", () => {
    expect(whatsappNumber(lead({ phone: null, raw_website: "https://wa.me/5493515559999" }))).toBe("5493515559999");
  });

  it("con un fijo no arma el enlace", () => {
    expect(whatsappNumber(lead({ phone: "0351 422-1234" }))).toBeNull();
    expect(whatsappNumber(lead({ phone: null }))).toBeNull();
  });

  it("el enlace lleva el texto codificado", () => {
    expect(whatsappUrl("5493515551234", "Hola, ¿cómo están?")).toBe("https://wa.me/5493515551234?text=Hola%2C%20%C2%BFc%C3%B3mo%20est%C3%A1n%3F");
  });
});

describe("textos de seguimiento", () => {
  const today = new Date(2026, 9, 19, 10, 0);
  it("días relativos", () => {
    expect(dayText("2026-10-19", today)).toBe("hoy");
    expect(dayText("2026-10-20", today)).toBe("mañana");
    expect(dayText("2026-10-18", today)).toBe("ayer");
    expect(dayText("2026-10-23", today)).toMatch(/23/);
    expect(addDays(3, today)).toBe("2026-10-22");
    expect(addDays(13, today)).toBe("2026-11-01");
  });

  it("avisos", () => {
    expect(followUpText({ kind: "due", date: "2026-10-19", days_late: 0 })).toBe("Volver a contactar hoy");
    expect(followUpText({ kind: "due", date: "2026-10-16", days_late: 3 })).toBe("Volver a contactar: venció hace 3 días");
    expect(followUpText({ kind: "stale", since: "x", hours: 73 })).toBe("Sin novedades hace 3 días");
  });
});
