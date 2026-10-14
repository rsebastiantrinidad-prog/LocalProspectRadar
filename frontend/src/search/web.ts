import type { Lead, SearchParams, WebsiteType } from "../api";
import type { MapZone } from "./MapView";

// Qué presencia web tiene cada negocio: el dato clave para prospectar.
export const WEB: Record<WebsiteType, { label: string; color: string; chip: string; help: string }> = {
  none: { label: "Sin web", color: "#ff7a1a", chip: "orange", help: "No declara ningún sitio en Maps" },
  social_media: { label: "Solo redes", color: "#f5c04a", chip: "yellow", help: "Su web en Maps es una red social (Instagram, Facebook…)" },
  aggregator: { label: "Agregador", color: "#6b9cff", chip: "blue", help: "Su web es un directorio o plataforma de terceros (turnos, delivery…)" },
  custom_domain: { label: "Dominio propio", color: "#93a1b8", chip: "", help: "Tiene sitio web propio" },
};

export const WEB_ORDER: WebsiteType[] = ["none", "social_media", "aggregator", "custom_domain"];

export function hasPosition(lead: Lead): lead is Lead & { latitude: number; longitude: number } {
  return lead.latitude != null && lead.longitude != null;
}

// La zona de una búsqueda ya hecha, a partir de sus parámetros guardados.
export function zoneFromParams(params: SearchParams): MapZone | null {
  const box = params.bbox?.split(",").map(Number);
  const bbox = box && box.length === 4 && box.every((n) => !Number.isNaN(n)) ? (box as [number, number, number, number]) : null;
  const center: [number, number] | null = params.lat != null && params.lon != null ? [params.lat, params.lon] : null;
  if (params.shape === "square" && bbox) return { center, shape: "square", radiusKm: null, bbox, points: [] };
  if (center) return { center, shape: "circle", radiusKm: params.radius_km ?? 0, bbox: null, points: [] };
  if (bbox) return { center: null, shape: "bbox", radiusKm: null, bbox, points: [] };
  return null; // zona en texto: se encuadra con los resultados
}
