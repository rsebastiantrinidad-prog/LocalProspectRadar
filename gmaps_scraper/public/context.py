"""Contexto público de un rubro en una zona, para cruzar con lo que dicen sus reseñas.

Fuentes abiertas, sin clave:
- Georef (datos.gob.ar): de la coordenada del análisis a provincia, departamento y municipio.
- IPC del INDEC por región y capítulo (datos.gob.ar): cuánto subieron los precios del rubro en el último
  año contra la inflación general de la región. Ayuda a leer las quejas de precios.
- Establecimientos productivos del CEP XXI (Ministerio de Economía): cuántos locales del rubro con
  empleados registrados hay en el departamento y cómo cambió. Da el tamaño del mercado.

Cada fuente se calcula por separado: si una falla (sin conexión), las otras igual responden.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import threading
from dataclasses import dataclass
from typing import Optional

from gmaps_scraper.public.cache import PublicCache, PublicDataError
from gmaps_scraper.public.rubros import IPC_CHAPTERS, activities_for, find_rubro, normalize

log = logging.getLogger(__name__)

GEOREF_URL = "https://apis.datos.gob.ar/georef/api/ubicacion?lat={lat:.5f}&lon={lon:.5f}"
_IPC = "https://infra.datos.gob.ar/catalog/sspm/dataset/145/distribution"
IPC_CHAPTERS_URL = f"{_IPC}/145.5/download/indice-precios-al-consumidor-apertura-por-capitulos-base-diciembre-2016-mensual.csv"
IPC_GENERAL_URL = f"{_IPC}/145.3/download/indice-precios-al-consumidor-nivel-general-base-diciembre-2016-mensual.csv"
_CEP = "https://cdn.produccion.gob.ar/cdn-cep/establecimientos-productivos"
CEP_BY_DEPT_URL = f"{_CEP}/Datos_por_departamento_y_actividad.csv"
CEP_ACTIVITIES_URL = f"{_CEP}/actividades_establecimientos.csv"

SOURCES = {
    "precios": {
        "title": "Precios del rubro",
        "publisher": "INDEC · IPC por región y capítulo",
        "url": "https://datos.gob.ar/dataset/indice-de-precios-al-consumidor-nacional-ipc-base-diciembre-2016",
        "note": "Variación de precios del capítulo del IPC que corresponde al rubro, contra el nivel general de la región.",
    },
    "mercado": {
        "title": "Mercado en la zona",
        "publisher": "CEP XXI · Ministerio de Economía",
        "url": "https://datos.produccion.gob.ar/dataset/distribucion-geografica-de-los-establecimientos-productivos",
        "note": "Locales con empleados registrados (SIPA) por actividad y departamento. Los que no tienen empleados "
                "(monotributistas solos) no figuran: el mercado real es más grande.",
    },
}

# Regiones del IPC (sufijo de las columnas del INDEC) por código de provincia de Georef.
_REGIONS = {
    "02": "gba", "06": "pampeana", "14": "pampeana", "30": "pampeana", "42": "pampeana", "82": "pampeana",
    "18": "nea", "22": "nea", "34": "nea", "54": "nea",
    "10": "noa", "38": "noa", "46": "noa", "66": "noa", "86": "noa", "90": "noa",
    "50": "cuyo", "70": "cuyo", "74": "cuyo",
    "26": "patagonia", "58": "patagonia", "62": "patagonia", "78": "patagonia", "94": "patagonia",
}
REGION_LABELS = {"gba": "GBA", "pampeana": "Región Pampeana", "nea": "Noreste", "noa": "Noroeste",
                 "cuyo": "Cuyo", "patagonia": "Patagonia"}
# Los 24 partidos del conurbano van con la región GBA; el resto de Buenos Aires, con la Pampeana.
_GBA_PARTIDOS = {normalize(p) for p in (
    "Almirante Brown", "Avellaneda", "Berazategui", "Esteban Echeverría", "Ezeiza", "Florencio Varela",
    "General San Martín", "Hurlingham", "Ituzaingó", "José C. Paz", "La Matanza", "Lanús", "Lomas de Zamora",
    "Malvinas Argentinas", "Merlo", "Moreno", "Morón", "Quilmes", "San Fernando", "San Isidro", "San Miguel",
    "Tigre", "Tres de Febrero", "Vicente López")}

TREND_MONTHS = 24


def region_for(province_id: str, department: Optional[str]) -> Optional[str]:
    region = _REGIONS.get(province_id)
    if province_id == "06" and department and normalize(department) in _GBA_PARTIDOS:
        return "gba"
    return region


def _rows(data: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def _float(value: Optional[str]) -> Optional[float]:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def _months_before(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    total = y * 12 + (m - 1) - n
    return f"{total // 12}-{total % 12 + 1:02d}"


@dataclass
class Zone:
    province_id: str
    province: str
    department_id: Optional[str]
    department: Optional[str]
    municipality: Optional[str]

    @property
    def region(self) -> Optional[str]:
        return region_for(self.province_id, self.department)

    def as_dict(self) -> dict:
        return {"provincia": self.province, "departamento": self.department, "municipio": self.municipality,
                "region": REGION_LABELS.get(self.region or "")}


class PublicContext:
    def __init__(self, cache: PublicCache) -> None:
        self.cache = cache
        self._lock = threading.Lock()
        self._ipc: Optional[tuple[float, dict[str, dict], dict[str, dict]]] = None
        self._cep: Optional[tuple[float, dict[int, list[tuple[int, int, int, int]]], dict[int, str]]] = None
        self._zones: dict[str, Zone] = {}

    # ------------------------------------------------------------------ zona

    def zone(self, lat: float, lon: float) -> Zone:
        key = f"{lat:.3f},{lon:.3f}"  # ~100 m: los negocios de un mismo análisis comparten la consulta
        if key in self._zones:
            return self._zones[key]
        path = self.cache.path(f"georef/{key.replace(',', '_')}.json", GEOREF_URL.format(lat=lat, lon=lon), max_age_days=365)
        data = json.loads(path.read_text(encoding="utf-8")).get("ubicacion") or {}
        prov = data.get("provincia") or {}
        if not prov.get("id"):
            raise PublicDataError("La coordenada no cae en Argentina")
        dept, muni = data.get("departamento") or {}, data.get("municipio") or {}
        zone = Zone(prov["id"], prov.get("nombre") or "", dept.get("id"), dept.get("nombre"), muni.get("nombre"))
        self._zones[key] = zone
        return zone

    # ------------------------------------------------------------------ precios (INDEC)

    def _ipc_tables(self) -> tuple[dict[str, dict], dict[str, dict]]:
        chapters = self.cache.path("ipc_capitulos.csv", IPC_CHAPTERS_URL, max_age_days=7)
        general = self.cache.path("ipc_nivel_general.csv", IPC_GENERAL_URL, max_age_days=7)
        stamp = max(chapters.stat().st_mtime, general.stat().st_mtime)
        with self._lock:
            if not self._ipc or self._ipc[0] != stamp:
                by_month = lambda rows: {r["indice_tiempo"][:7]: r for r in rows}  # noqa: E731
                self._ipc = (stamp, by_month(_rows(chapters.read_bytes())), by_month(_rows(general.read_bytes())))
            return self._ipc[1], self._ipc[2]

    def prices(self, zone: Zone, chapter: Optional[str]) -> dict:
        if not chapter:
            return {"error": "No sé a qué capítulo del IPC corresponde este rubro."}
        region = zone.region
        if not region:
            return {"error": "No se reconoce la región del IPC de esta zona."}
        chapters, general = self._ipc_tables()
        col, gcol = f"ipc_{chapter}_{region}", f"ipc_ng_{region}"
        series = []
        for month in sorted(chapters):
            ch, ng = _float(chapters[month].get(col)), _float((general.get(month) or {}).get(gcol))
            if ch is not None and ng is not None:
                series.append((month, ch, ng))
        if len(series) < 13:
            raise PublicDataError(f"El INDEC no tiene la serie {col}")
        values = dict((m, (ch, ng)) for m, ch, ng in series)
        last, (ch, ng) = series[-1][0], series[-1][1:]
        before = values.get(_months_before(last, 12))
        prev = values.get(_months_before(last, 1))
        recent = series[-TREND_MONTHS:]
        base_ch, base_ng = recent[0][1], recent[0][2]
        return {
            "region": REGION_LABELS[region], "chapter": IPC_CHAPTERS[chapter], "last_month": last,
            "yoy": round(ch / before[0] - 1, 4) if before else None,
            "yoy_general": round(ng / before[1] - 1, 4) if before else None,
            "mom": round(ch / prev[0] - 1, 4) if prev else None,
            "mom_general": round(ng / prev[1] - 1, 4) if prev else None,
            # índice = 100 al comienzo de la ventana, para comparar las dos curvas en un mismo eje
            "series": [[m, round(c / base_ch * 100, 2), round(g / base_ng * 100, 2)] for m, c, g in recent],
        }

    # ------------------------------------------------------------------ mercado (CEP XXI)

    def _cep_tables(self) -> tuple[dict[int, list[tuple[int, int, int, int]]], dict[int, str]]:
        dept = self.cache.path("cep_departamento_actividad.csv", CEP_BY_DEPT_URL, max_age_days=60)
        acts = self.cache.path("cep_actividades.csv", CEP_ACTIVITIES_URL, max_age_days=180)
        stamp = max(dept.stat().st_mtime, acts.stat().st_mtime)
        with self._lock:
            if not self._cep or self._cep[0] != stamp:
                by_dept: dict[int, list[tuple[int, int, int, int]]] = {}
                for r in _rows(dept.read_bytes()):
                    try:  # (año, actividad, establecimientos, empleo)
                        row = (int(r["anio"]), int(r["clae6"]), int(float(r["Establecimientos"] or 0)), int(float(r["Empleo"] or 0)))
                    except (KeyError, ValueError):
                        continue
                    by_dept.setdefault(int(r["in_departamentos"]), []).append(row)
                activities = {int(r["clae6"]): r["clae6_desc"] for r in _rows(acts.read_bytes()) if r.get("clae6", "").isdigit()}
                self._cep = (stamp, by_dept, activities)
            return self._cep[1], self._cep[2]

    def market(self, zone: Zone, sector: str) -> dict:
        if not zone.department_id:
            return {"error": "No se reconoce el departamento de esta zona."}
        by_dept, activities = self._cep_tables()
        rubro, codes = activities_for(sector, activities)
        if not codes:
            return {"error": "No encontré la actividad oficial (CLAE) de este rubro."}
        rows = [r for r in by_dept.get(int(zone.department_id), []) if r[1] in codes]
        years = sorted({r[0] for r in by_dept.get(int(zone.department_id), [])})
        if not years:
            return {"error": f"El CEP XXI no tiene datos de {zone.department}."}
        year = years[-1]
        prev_year = year - 1 if year - 1 in years else None

        def total(y: Optional[int], code: Optional[int] = None, idx: int = 2) -> Optional[int]:
            if y is None:
                return None
            return sum(r[idx] for r in rows if r[0] == y and (code is None or r[1] == code))

        establishments, employment = total(year) or 0, total(year, idx=3) or 0
        return {
            "department": zone.department, "province": zone.province, "year": year, "prev_year": prev_year,
            "rubro": rubro.label if rubro else None, "guessed": rubro is None,
            "activities": [{"code": c, "name": activities.get(c, str(c)), "establishments": total(year, c) or 0,
                            "prev_establishments": total(prev_year, c), "employment": total(year, c, 3) or 0} for c in codes],
            "establishments": establishments, "prev_establishments": total(prev_year),
            "employment": employment,
            "employees_per_establishment": round(employment / establishments, 1) if establishments else None,
        }

    # ------------------------------------------------------------------ todo junto

    def sector(self, sector: str, lat: Optional[float], lon: Optional[float], sources: set[str]) -> dict:
        rubro = find_rubro(sector)
        out: dict = {"sector": sector, "zone": None,
                     "rubro": {"label": rubro.label, "ipc_chapter": IPC_CHAPTERS.get(rubro.ipc or "")} if rubro else None}
        if lat is None or lon is None:
            for key in sources:
                out[key] = {"error": "Los negocios de este rubro no tienen ubicación."}
            return out
        try:
            zone = self.zone(lat, lon)
            out["zone"] = zone.as_dict()
        except PublicDataError as e:
            for key in sources:
                out[key] = {"error": str(e)}
            return out
        for key, compute in (("precios", lambda: self.prices(zone, rubro.ipc if rubro else None)),
                             ("mercado", lambda: self.market(zone, sector))):
            if key not in sources:
                continue
            try:
                out[key] = compute()
            except PublicDataError as e:
                out[key] = {"error": str(e)}
            except Exception as e:  # noqa: BLE001 - una fuente rota no tumba el resto
                log.exception("Falló el contexto público %s para %s", key, sector)
                out[key] = {"error": f"No se pudo calcular ({e.__class__.__name__})."}
        return out
