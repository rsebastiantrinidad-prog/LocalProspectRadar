import L from "leaflet";
import { useEffect, useRef } from "react";

// Mapa con Leaflet y teselas de OpenStreetMap (sin claves). Se oscurecen con un filtro CSS para que
// combinen con el modo oscuro; los marcadores no se filtran.

export interface MapZone {
  center: [number, number] | null;
  shape: "circle" | "square" | "bbox";
  radiusKm: number | null;
  bbox: [number, number, number, number] | null; // min_lat, max_lat, min_lon, max_lon
  points: [number, number][];
}

export interface MapMarker {
  id: string;
  lat: number;
  lon: number;
  color: string;
  title: string;
  popup: () => HTMLElement;
}

const CORDOBA: [number, number] = [-31.4201, -64.1888];
const TEAL = "#22c7be";

const centerIcon = L.divIcon({
  className: "center-pin",
  html: '<div class="center-pin-badge"><img src="/isotipo.png" alt="" /></div>',
  iconSize: [42, 50],
  iconAnchor: [21, 50],
});

function zoneBounds(zone: MapZone): L.LatLngBounds | null {
  if (zone.bbox) {
    const [a, b, c, d] = zone.bbox;
    return L.latLngBounds([a, c], [b, d]);
  }
  if (zone.center) {
    // un círculo de radio 0 es una sola búsqueda: se encuadra ~1 km alrededor
    return L.latLng(zone.center).toBounds(Math.max(zone.radiusKm ?? 0, 0.5) * 2000);
  }
  return null;
}

export function MapView({ zone, showPoints, markers, selectedId, fitKey, onPick, onMarkerClick }: {
  zone: MapZone | null;
  showPoints: boolean;
  markers: MapMarker[];
  selectedId: string | null;
  fitKey: string;
  onPick?: (lat: number, lon: number) => void;
  onMarkerClick?: (id: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layers = useRef<{ zone: L.LayerGroup; points: L.LayerGroup; markers: L.LayerGroup } | null>(null);
  const byId = useRef(new Map<string, L.CircleMarker>());
  const handlers = useRef({ onPick, onMarkerClick });
  handlers.current = { onPick, onMarkerClick };

  // crear el mapa una sola vez
  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, { preferCanvas: true, zoomSnap: 0.5, zoomControl: true, attributionControl: true }).setView(CORDOBA, 12);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(m);
    layers.current = { zone: L.layerGroup().addTo(m), points: L.layerGroup().addTo(m), markers: L.layerGroup().addTo(m) };
    m.on("click", (e: L.LeafletMouseEvent) => handlers.current.onPick?.(e.latlng.lat, e.latlng.lng));
    const resize = new ResizeObserver(() => m.invalidateSize());
    resize.observe(box.current);
    map.current = m;
    return () => {
      resize.disconnect();
      m.remove();
      map.current = null;
    };
  }, []);

  // zona: forma, pin central y puntos de búsqueda
  useEffect(() => {
    const l = layers.current;
    if (!l) return;
    l.zone.clearLayers();
    l.points.clearLayers();
    if (!zone) return;
    const style = { color: TEAL, weight: 2, fillColor: TEAL, fillOpacity: 0.08, interactive: false };
    if (zone.bbox) {
      const [a, b, c, d] = zone.bbox;
      L.rectangle([[a, c], [b, d]], style).addTo(l.zone);
    } else if (zone.center && zone.radiusKm) {
      L.circle(zone.center, { ...style, radius: zone.radiusKm * 1000 }).addTo(l.zone);
    }
    if (zone.center) L.marker(zone.center, { icon: centerIcon, interactive: false, keyboard: false }).addTo(l.zone);
    if (showPoints) {
      for (const p of zone.points) {
        L.circleMarker(p, { radius: 4, color: "#0a1020", weight: 1.5, fillColor: TEAL, fillOpacity: 1, interactive: false }).addTo(l.points);
      }
    }
  }, [zone, showPoints]);

  // negocios
  useEffect(() => {
    const l = layers.current;
    if (!l) return;
    l.markers.clearLayers();
    byId.current.clear();
    for (const mk of markers) {
      const circle = L.circleMarker([mk.lat, mk.lon], {
        radius: 7, color: "#0a1020", weight: 2, fillColor: mk.color, fillOpacity: 0.95,
      })
        .bindTooltip(mk.title, { direction: "top", offset: [0, -6] })
        .bindPopup(mk.popup, { maxWidth: 300 })
        .on("click", () => handlers.current.onMarkerClick?.(mk.id))
        .addTo(l.markers);
      byId.current.set(mk.id, circle);
    }
  }, [markers]);

  // negocio elegido desde la tabla: resaltarlo y abrir su ficha
  useEffect(() => {
    byId.current.forEach((c, id) => c.setStyle(id === selectedId ? { radius: 11, color: "#ffffff", weight: 3 } : { radius: 7, color: "#0a1020", weight: 2 }));
    const chosen = selectedId ? byId.current.get(selectedId) : undefined;
    if (chosen && map.current) {
      chosen.bringToFront().openPopup();
      if (!map.current.getBounds().contains(chosen.getLatLng())) map.current.panTo(chosen.getLatLng());
    }
  }, [selectedId, markers]);

  // encuadre: la zona y los negocios, solo cuando cambia `fitKey` (no con cada resultado nuevo, para no
  // mover el mapa mientras se mira)
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const bounds = zone ? zoneBounds(zone) : null;
    const all = markers.length ? L.latLngBounds(markers.map((mk) => [mk.lat, mk.lon] as [number, number])) : null;
    const target = bounds && all ? bounds.extend(all) : bounds ?? all;
    if (target?.isValid()) m.fitBounds(target, { padding: [24, 24], maxZoom: 16 });
  }, [fitKey]);

  return <div ref={box} className="map map-dark" role="application" aria-label="Mapa de la zona de búsqueda" />;
}
