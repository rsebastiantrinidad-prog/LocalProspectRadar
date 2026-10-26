// Ubicación actual del navegador para usarla como centro de la búsqueda. Pide permiso al usarla; funciona en
// localhost y en https (desde otro equipo por http el navegador la bloquea). En una PC suele ser aproximada
// (por Wi-Fi o IP): se puede corregir haciendo clic en el mapa.

export interface Position {
  lat: number;
  lon: number;
  accuracyM: number | null;
}

export function locationErrorText(e: unknown): string {
  const code = (e as { code?: number })?.code;
  if (code === 1) return "No tengo permiso para ver tu ubicación. Habilitala en el candado de la barra de direcciones y probá de nuevo.";
  if (code === 2) return "No pude saber dónde estás (sin señal de ubicación). Pegá la coordenada o hacé clic en el mapa.";
  if (code === 3) return "Tardó demasiado en responder. Probá de nuevo.";
  return "Este navegador no puede darme tu ubicación. Pegá la coordenada o hacé clic en el mapa.";
}

export function currentPosition(): Promise<Position> {
  return new Promise((resolve, reject) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) return reject(new Error("sin geolocalización"));
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lon: p.coords.longitude, accuracyM: p.coords.accuracy ?? null }),
      reject,
      { enableHighAccuracy: true, timeout: 15_000, maximumAge: 60_000 },
    );
  });
}

export function coordText(p: Position): string {
  return `${p.lat.toFixed(6)}, ${p.lon.toFixed(6)}`;
}
