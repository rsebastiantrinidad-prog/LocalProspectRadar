"""Cruce con datos públicos (INDEC, CEP XXI, Georef) sin red: cada URL responde con datos armados acá."""
import json
import os
import time

import pytest

from gmaps_scraper.public import context as ctx
from gmaps_scraper.public.cache import PublicCache, PublicDataError
from gmaps_scraper.public.context import PublicContext, region_for
from gmaps_scraper.public.rubros import activities_for, find_rubro, guess_activities
from tests.test_api import make_client  # noqa: F401  (fixture)

CORDOBA = (-31.4163, -64.1830)
LANUS = (-34.70, -58.39)


def _months(n_years=3):
    return [f"{y}-{m:02d}" for y in range(2024, 2024 + n_years) for m in range(1, 13)][:33]  # 2024-01 .. 2026-09


def ipc_chapters_csv() -> bytes:
    cols = [f"ipc_{ch}_{reg}" for reg in ("gba", "pampeana") for ch in ("restaurantes_hoteles", "salud", "recreacion_cultura")]
    lines = ["indice_tiempo," + ",".join(cols)]
    for i, m in enumerate(_months()):
        # restaurantes sube 3% por mes, salud 1% y recreación 2,5%; igual en las dos regiones
        values = [100 * 1.03 ** i, 100 * 1.01 ** i, 100 * 1.025 ** i] * 2
        lines.append(f"{m}-01," + ",".join(f"{v:.4f}" for v in values))
    lines.append("2026-10-01," + ",".join("" for _ in cols))  # el INDEC deja filas vacías al final
    return "\n".join(lines).encode()


def ipc_general_csv() -> bytes:
    lines = ["indice_tiempo,ipc_ng_nacional,ipc_ng_gba,ipc_ng_pampeana"]
    for i, m in enumerate(_months()):
        v = 100 * 1.02 ** i
        lines.append(f"{m}-01,{v:.4f},{v:.4f},{v:.4f}")
    return "\n".join(lines).encode()


def cep_dept_csv() -> bytes:
    rows = ["anio,in_departamentos,departamento,provincia_id,provincia,clae6,clae2,letra,Empleo,Establecimientos,empresas_exportadoras"]
    for anio, vets, shops in ((2021, 18, 49), (2022, 20, 62)):
        rows.append(f"{anio},14014,Capital,14,Córdoba,750000,75,M,{vets * 2},{vets},0")
        rows.append(f"{anio},14014,Capital,14,Córdoba,477470,47,G,{shops * 2},{shops},0")
        rows.append(f"{anio},14014,Capital,14,Córdoba,960201,96,S,100,40,0")
        rows.append(f"{anio},6434,Lanús,6,Buenos Aires,750000,75,M,30,10,0")
    return "\n".join(rows).encode()


def cep_activities_csv() -> bytes:
    return "\n".join([
        "clae6,clae2,letra,clae6_desc,clae2_desc,letra_desc",
        '750000,75,M,Servicios veterinarios,Veterinarias,SERVICIOS',
        '477470,47,G,"Venta al por menor de productos veterinarios, animales domésticos y alimento balanceado para mascotas",Comercio,COMERCIO',
        '960201,96,S,Servicios de peluquería,Servicios personales,SERVICIOS',
        '960202,96,S,"Servicios de tratamiento de belleza, excepto los de peluquería",Servicios personales,SERVICIOS',
        '477220,47,G,"Venta al por menor de calzado, excepto el ortopédico y el deportivo",Comercio,COMERCIO',
        '152011,15,C,Fabricación de calzado de cuero,Industria,INDUSTRIA',
    ]).encode("utf-8")


def georef(lat, lon) -> bytes:
    if (lat, lon) == LANUS:
        place = {"provincia": {"id": "06", "nombre": "Buenos Aires"}, "departamento": {"id": "06434", "nombre": "Lanús"},
                 "municipio": {"id": "060434", "nombre": "Lanús"}}
    elif lat > 0:
        place = {"provincia": {"id": None, "nombre": None}, "departamento": {"id": None}, "municipio": {"id": None}}
    else:
        place = {"provincia": {"id": "14", "nombre": "Córdoba"}, "departamento": {"id": "14014", "nombre": "Capital"},
                 "municipio": {"id": "140077", "nombre": "Córdoba"}}
    return json.dumps({"ubicacion": {**place, "lat": lat, "lon": lon}}).encode()


class FakeWeb:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.down = False

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        if self.down:
            raise ConnectionError("sin conexión")
        if url.startswith("https://apis.datos.gob.ar/georef"):
            q = dict(p.split("=") for p in url.split("?")[1].split("&"))
            return georef(round(float(q["lat"]), 4), round(float(q["lon"]), 4))
        return {ctx.IPC_CHAPTERS_URL: ipc_chapters_csv, ctx.IPC_GENERAL_URL: ipc_general_csv,
                ctx.CEP_BY_DEPT_URL: cep_dept_csv, ctx.CEP_ACTIVITIES_URL: cep_activities_csv}[url]()


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
def public(tmp_path, web):
    return PublicContext(PublicCache(tmp_path / "public", web))


# --------------------------------------------------------------------------- rubros

@pytest.mark.parametrize("sector,label", [
    ("Veterinarias", "Veterinarias"), ("cafeterías", "Cafeterías y bares"), ("bares", "Cafeterías y bares"),
    ("barberías", "Peluquerías y barberías"), ("almacén de barrio", "Supermercados y almacenes"),
    ("gomerias", "Gomerías y neumáticos"), ("lavadero de autos", "Lavaderos de autos"), ("ferreterías", "Ferreterías"),
    ("publicidad", None), ("motores eléctricos", None),
])
def test_rubros_are_recognized_by_word_starts(sector, label):
    rubro = find_rubro(sector)
    assert (rubro.label if rubro else None) == label


def test_unknown_rubros_fall_back_to_retail_or_service_activities():
    acts = {477220: "Venta al por menor de calzado, excepto el ortopédico", 152011: "Fabricación de calzado de cuero",
            960201: "Servicios de peluquería"}
    assert guess_activities("calzados", acts) == [477220], "sin fábricas ni mayoristas"
    assert guess_activities("xy", acts) == []
    rubro, codes = activities_for("zapaterías de calzado", acts)
    assert rubro.label == "Calzado" and codes == [477220], "de la tabla, solo las actividades que existen"


def test_ipc_regions_split_greater_buenos_aires():
    assert region_for("14", "Capital") == "pampeana"
    assert region_for("06", "Lanús") == "gba" and region_for("06", "Bahía Blanca") == "pampeana"
    assert region_for("02", "Comuna 1") == "gba" and region_for("99", None) is None


# --------------------------------------------------------------------------- cruces

def test_prices_compare_the_rubro_with_general_inflation(public):
    out = public.sector("cafeterías", *CORDOBA, {"precios"})
    assert out["zone"] == {"provincia": "Córdoba", "departamento": "Capital", "municipio": "Córdoba", "region": "Región Pampeana"}
    assert out["rubro"] == {"label": "Cafeterías y bares", "ipc_chapter": "Restaurantes y hoteles"}
    p = out["precios"]
    assert p["last_month"] == "2026-09" and p["chapter"] == "Restaurantes y hoteles", "las filas vacías del final no cuentan"
    assert p["yoy"] == pytest.approx(1.03 ** 12 - 1, abs=1e-3) and p["yoy_general"] == pytest.approx(1.02 ** 12 - 1, abs=1e-3)
    assert p["mom"] == pytest.approx(0.03, abs=1e-3)
    assert len(p["series"]) == 24 and p["series"][0][1:] == [100, 100], "las dos curvas arrancan en 100"
    assert p["series"][-1][1] > p["series"][-1][2], "los precios del rubro corrieron más que la inflación"
    assert "mercado" not in out, "solo las fuentes pedidas"


def test_market_counts_establishments_of_the_rubro_in_the_department(public):
    m = public.sector("veterinarias", *CORDOBA, {"mercado"})["mercado"]
    assert m["department"] == "Capital" and m["year"] == 2022 and m["prev_year"] == 2021
    assert m["establishments"] == 82 and m["prev_establishments"] == 67 and m["employment"] == 164
    assert m["employees_per_establishment"] == 2.0 and m["rubro"] == "Veterinarias" and not m["guessed"]
    assert [a["code"] for a in m["activities"]] == [750000, 477470]
    assert m["activities"][0] == {"code": 750000, "name": "Servicios veterinarios", "establishments": 20,
                                  "prev_establishments": 18, "employment": 40}
    lanus = public.sector("veterinarias", *LANUS, {"mercado", "precios"})
    assert lanus["mercado"]["establishments"] == 10 and lanus["precios"]["region"] == "GBA"


def test_each_source_fails_on_its_own(public, web):
    out = public.sector("rubro inventado", *CORDOBA, {"precios", "mercado"})
    assert "capítulo del IPC" in out["precios"]["error"] and "CLAE" in out["mercado"]["error"]
    abroad = public.sector("veterinarias", 40.4, -3.7, {"precios"})
    assert abroad["zone"] is None and "Argentina" in abroad["precios"]["error"]
    nowhere = public.sector("veterinarias", None, None, {"mercado"})
    assert "ubicación" in nowhere["mercado"]["error"]


def test_files_are_downloaded_once_and_old_copies_cover_outages(tmp_path, web):
    cache = PublicCache(tmp_path / "public", web)
    first = cache.path("ipc.csv", ctx.IPC_GENERAL_URL, max_age_days=7)
    cache.path("ipc.csv", ctx.IPC_GENERAL_URL, max_age_days=7)
    assert web.calls.count(ctx.IPC_GENERAL_URL) == 1, "fresca: no se vuelve a bajar"

    old = time.time() - 8 * 86_400
    os.utime(first, (old, old))
    web.down = True
    assert cache.path("ipc.csv", ctx.IPC_GENERAL_URL, max_age_days=7).read_bytes() == first.read_bytes(), "vencida y sin red: la vieja"
    with pytest.raises(PublicDataError, match="No se pudo descargar"):
        cache.path("otro.csv", ctx.IPC_CHAPTERS_URL, max_age_days=7)


# --------------------------------------------------------------------------- API

def test_context_endpoint(make_client, web):
    client = make_client(public_fetch=web)
    body = {"sources": ["precios", "mercado"], "sectors": [
        {"sector": "veterinarias", "lat": CORDOBA[0], "lon": CORDOBA[1]}, {"sector": "peluquerías", "lat": None, "lon": None}]}
    data = client.post("/api/sector/context", json=body).json()
    assert set(data["sources"]) == {"precios", "mercado"} and "INDEC" in data["sources"]["precios"]["publisher"]
    vets, hair = data["sectors"]
    assert vets["mercado"]["establishments"] == 82 and vets["precios"]["chapter"] == "Recreación y cultura"
    assert "ubicación" in hair["precios"]["error"]

    web.down = True  # sin red y sin copias: error por fuente, nunca un 500
    fresh = make_client(public_fetch=web)
    other = {"sources": ["precios"], "sectors": [{"sector": "veterinarias", "lat": -32.9, "lon": -60.6}]}
    r = fresh.post("/api/sector/context", json=other)
    assert r.status_code == 200 and "No se pudo descargar" in r.json()["sectors"][0]["precios"]["error"]
    assert client.post("/api/sector/context", json={**body, "sources": ["clima"]}).status_code == 422
