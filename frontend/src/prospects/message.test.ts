import { describe, expect, it } from "vitest";

import type { Lead } from "../api";
import { addDays, dayText, followUpText } from "./followup";
import { displayName, insights, proposalMessage, ratingText, rubro, shortName, suggestedMessage, whatsappNumber, whatsappUrl } from "./message";

function lead(extra: Partial<Lead> = {}): Lead {
  return {
    id: "a", name: "Ferretería Shop", query_category: "ferreterias", detected_category: "Ferretería", address: null,
    phone: "0351 422-1234", raw_website: null, website_type: "none", rating: 4.2, reviews_count: 219,
    latitude: null, longitude: null, maps_url: null, lead_score: 90, distance_km: null, ...extra,
  };
}

function rep(reviews: [number, string][], topics: [string, number][] = []): Lead["reputation"] {
  return {
    stars: {}, total: 100, negative_ratio: 0.05, positive_ratio: 0.85,
    topics: topics.map(([topic, count]) => ({ topic, count })),
    reviews: reviews.map(([stars, text]) => ({ stars, text, date: "Hace 3 meses", owner_replied: false })),
  };
}

const SENDER = { name: "Sebastián", company: "Driven By People", proposalUrl: "https://dbp-fierro.vercel.app/" };

describe("mensaje sugerido", () => {
  it("cita una frase real de un cliente que elogia algo concreto, y su rating", () => {
    const l = lead({
      name: "Ferretería El Nuevo Hornero", rating: 4.7, reviews_count: 72,
      reputation: rep([[5, "Fui a buscar un remo. Excelente atención, precio y calidad de productos, sin hablar de la variedad!!! 👌"]]),
    });
    const text = suggestedMessage(l, SENDER);
    expect(text).toContain("Hola, ¿cómo andás? Soy Sebastián, de Driven By People.");
    expect(text).toContain("hay una que lo dice todo: «Excelente atención, precio y calidad de productos, sin hablar de la variedad!».");
    expect(text).toContain("Con 4,7 ★ en 72 reseñas, se nota que te recomiendan.");
    expect(text).toContain("¿Te muestro cómo podría verse tu ferretería con eso resuelto? Es sin costo y te lo paso por acá.");
    expect(text).not.toContain("http");  // la propuesta va en el segundo mensaje
    expect(text.length).toBeLessThan(560);
  });

  it("no cita frases sin elogio ni elogios con chicana", () => {
    const i = insights(lead({ reputation: rep([
      [5, "Fui para comprar un toma corriente y me atendió Juan. Realmente excelente, me explicó todo 10/10"],
      [5, "Tienen de todo, menos simpatía."],
      [1, "Excelente lugar para perder plata, todo carísimo"],
    ]) }));
    expect(i.quotes).toEqual(["Realmente excelente, me explicó todo 10/10"]);
  });

  it("prefiere la cita que dice más cosas concretas", () => {
    const i = insights(lead({ reputation: rep([[5, "Muy buena atención."], [5, "Excelente atención, buenos precios, trato amable"]]) }));
    expect(i.quotes[0]).toBe("Excelente atención, buenos precios, trato amable");
  });

  it("sin textos usa lo que destacan los temas de Maps, pero no los ambiguos como precios", () => {
    const l = lead({ rating: 4.4, reviews_count: 205, reputation: rep([], [["precios", 30], ["surtido", 14], ["domingo", 5]]) });
    expect(insights(l).praises.map((p) => p.key)).toEqual(["surtido"]);
    expect(suggestedMessage(l, SENDER)).toContain("Estuve viendo Ferretería Shop en Google: 4,4 ★ en 205 reseñas, y lo que más destacan tus clientes es que tienen de todo.");
    // con mal rating, un tema suelto no es un elogio
    expect(insights(lead({ rating: 3.6, reputation: rep([], [["surtido", 14]]) })).praises).toEqual([]);
  });

  it("sin nada para destacar: el rating, con un reconocimiento si es muy bueno", () => {
    expect(suggestedMessage(lead({ rating: 4.8, reviews_count: 149 }), SENDER)).toContain("4,8 ★ en 149 reseñas, y eso no se consigue fácil.");
    expect(suggestedMessage(lead({ rating: 4.1, reviews_count: 100 }), SENDER)).toContain("Estuve viendo Ferretería Shop en Google: 4,1 ★ en 100 reseñas.");
    const none = suggestedMessage(lead({ rating: null, reviews_count: 0 }), SENDER);
    expect(none).toContain("Encontré Ferretería Shop en Google Maps.");
    expect(none).not.toContain("★");
  });

  it("lo que falta, en una línea, según su presencia web", () => {
    expect(suggestedMessage(lead(), SENDER)).toContain("Lo que no encontré es una página donde quien te busca vea qué tenés y te escriba directo.");
    expect(suggestedMessage(lead({ website_type: "social_media", raw_website: "https://instagram.com/x" }), SENDER))
      .toContain("Vi que te movés por Instagram, pero no encontré una página propia");
    expect(suggestedMessage(lead({ website_type: "aggregator" }), SENDER)).toContain("dependés de una plataforma de terceros");
    const custom = suggestedMessage(lead({ website_type: "custom_domain", raw_website: "https://x.com.ar" }), SENDER);
    expect(custom).toContain("¿Te las paso por acá?");
    const profile = { hours: false, about: true, booking: false, order: false, menu: false };
    expect(suggestedMessage(lead({ maps_profile: profile }), SENDER)).toContain("Además, en la ficha no figuran los horarios.");
    expect(suggestedMessage(lead({ maps_profile: { ...profile, hours: true } }), SENDER)).not.toContain("no figuran los horarios");
  });

  it("se puede elegir otra cita o ninguna", () => {
    const l = lead({ reputation: rep([[5, "Excelente atención y asesoramiento"]]) });
    expect(suggestedMessage(l, SENDER, null)).not.toContain("«");
  });

  it("el segundo mensaje lleva la propuesta y el próximo paso", () => {
    const text = proposalMessage(lead({ name: "GRADIMAQ SAS - Venta y reparaciones de maquinas" }), SENDER);
    expect(text).toContain("¡Buenísimo! Te paso la propuesta: https://dbp-fierro.vercel.app/");
    expect(text).toContain("armo una vista previa con los datos de Gradimaq, sin costo");
  });

  it("nombres como los diría una persona", () => {
    expect(shortName("GRADIMAQ SAS - Venta y reparaciones de maquinas de coser, cortar y bordar -")).toBe("Gradimaq");
    expect(shortName("Mundo Ruedas cordoba sas")).toBe("Mundo Ruedas");
    expect(shortName("Ferreteria Gran Avenida S.R.L.")).toBe("Ferreteria Gran Avenida");
    expect(shortName("FERRELEC Ferretería [General Paz]")).toBe("FERRELEC Ferretería");
    expect(shortName("Ferretería Góngora (Corralon)")).toBe("Ferretería Góngora");
    expect(shortName("Ferretería ''Centro''")).toBe("Ferretería Centro");
    expect(shortName("Ferretería- cerrajería La Trejo")).toBe("Cerrajería La Trejo");
    expect(shortName("faber – FERRETERIA")).toBe("faber");
    expect(shortName("Pranzo e cafe")).toBe("Pranzo e cafe");
  });

  it("formatea el rating y las reseñas como Maps (coma decimal, punto de miles)", () => {
    expect(ratingText(lead({ rating: 4, reviews_count: 1139 }))).toBe("★ 4,0 con 1.139 reseñas");
    expect(ratingText(lead({ rating: 5, reviews_count: 1 }))).toBe("★ 5,0 con 1 reseña");
    expect(ratingText(lead({ rating: null, reviews_count: 0 }))).toBeNull();
    expect(rubro(lead({ detected_category: null }))).toBe("Ferreterias");
  });

  it("los nombres en mayúsculas se leen normales y las siglas quedan", () => {
    expect(displayName("FERRETERIA SAN LORENZO")).toBe("Ferreteria San Lorenzo");
    expect(displayName("BARBERIA POPULAR (BP)")).toBe("Barberia Popular (BP)");
    expect(displayName("CASA DE LA CERVEZA")).toBe("Casa de la Cerveza");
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
