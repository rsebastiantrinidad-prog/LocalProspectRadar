// Datos de prueba del panel: dos rubros con dolores distintos, para verificar cruces y lecturas.
import type { DashboardData, DashBusiness, DashReview, WebsiteType } from "../api";

const THEMES = [
  { key: "trato", title: "Trato y atención" }, { key: "espera", title: "Esperas y demoras" },
  { key: "organizacion", title: "Organización" }, { key: "precios", title: "Precios y cobros" },
  { key: "calidad", title: "Calidad del servicio o producto" }, { key: "negligencia", title: "Negligencia y profesionalismo" },
  { key: "comunicacion", title: "Comunicación y disponibilidad" }, { key: "higiene", title: "Higiene e instalaciones" },
  { key: "posventa", title: "Reclamos y posventa" }, { key: "honestidad", title: "Honestidad y confianza" }, { key: "otro", title: "Otro" },
];

function business(id: string, sector: string, web: WebsiteType | null, negative: number): DashBusiness {
  return { id, name: `Negocio ${id}`, sector, reviews_total: 100, negative_ratio: negative, positive_ratio: 1 - negative - 0.05,
    analyzed: 0, website_type: web, website: null, rating: 4, phone: `351-${id}`, address: null, category: null, lat: null, lon: null,
    maps_url: `https://maps.google.com/?q=${id}`, fetched_at: null, saved: false };
}

// veterinarias: casi todas las quejas son "no atienden el teléfono" (comunicación, resoluble)
// peluquerías: casi todas son "corte mal hecho" (calidad, no resoluble con tecnología)
export function dashboardFixture(): DashboardData {
  const businesses = [
    business("v1", "veterinarias", "none", 0.3), business("v2", "veterinarias", "social_media", 0.2),
    business("v3", "veterinarias", "custom_domain", 0.1),
    business("p1", "peluquerias", "none", 0.25), business("p2", "peluquerias", null, 0.15),
  ];
  const reviews: DashReview[] = [];
  let n = 0;
  const add = (lead: string, month: string, problems: [string, string, number][], stars = 1, replied = false) =>
    reviews.push([`r${n++}`, lead, stars, month, replied, problems]);
  for (const lead of ["v1", "v2", "v3"]) {
    for (let i = 0; i < 5; i++) add(lead, `2026-0${1 + i}`, [["comunicacion", "no atienden el teléfono", 2]]);
  }
  add("v1", "2024-03", [["negligencia", "diagnóstico equivocado", 3]]);
  add("v1", "2024-04", [["negligencia", "diagnóstico equivocado", 3]], 2, true);
  for (const lead of ["p1", "p2"]) {
    for (let i = 0; i < 6; i++) add(lead, `2025-1${i % 3}`, [["calidad", "corte mal hecho", 2]], 2);
  }
  add("p1", "2025-11", [["precios", "cobro extra sin aviso", 2]], 3);
  add("p2", "2025-12", []); // reseña sin problema concreto
  for (const b of businesses) b.analyzed = reviews.filter((r) => r[1] === b.id).length;
  // las veterinarias se relevaron el 20 de mayo: mayo de 2026 quedó a medias; las peluquerías, ya cerrado diciembre
  for (const b of businesses) b.fetched_at = b.sector === "veterinarias" ? "2026-05-20" : "2026-01-05";
  businesses[0].lat = -31.42; businesses[0].lon = -64.18; businesses[1].lat = -31.40; businesses[1].lon = -64.20;
  businesses[3].lat = -31.41; businesses[3].lon = -64.19;
  return { themes: THEMES, sectors: ["peluquerias", "veterinarias"], businesses, reviews };
}
