"""Qué actividad oficial (CLAE, la de AFIP) y qué capítulo del IPC corresponden a cada rubro.

El rubro lo escribe el usuario ("veterinarias", "gomerías"), así que se reconoce por el comienzo de las
palabras. Si no está en la tabla, se buscan actividades de comercio o servicios cuya descripción contenga
la palabra (sin capítulo del IPC: ahí no se adivina).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

# Capítulos del IPC del INDEC, con la clave de sus columnas en datos.gob.ar.
IPC_CHAPTERS = {
    "alimentos_bebidas_no_alcoholicas": "Alimentos y bebidas no alcohólicas",
    "bebidas_alcoholicas_tabaco": "Bebidas alcohólicas y tabaco",
    "prendas_vestir_calzado": "Prendas de vestir y calzado",
    "vivienda_agua_electricidad_combustibles": "Vivienda, agua, electricidad y combustibles",
    "equipamiento_mantenimientos_hogar": "Equipamiento y mantenimiento del hogar",
    "salud": "Salud",
    "transporte": "Transporte",
    "comunicaciones": "Comunicación",
    "recreacion_cultura": "Recreación y cultura",
    "educacion": "Educación",
    "restaurantes_hoteles": "Restaurantes y hoteles",
    "bienes_servicios_varios": "Bienes y servicios varios",
}


@dataclass(frozen=True)
class Rubro:
    label: str
    roots: tuple[str, ...]      # comienzos de palabra que lo identifican (sin tildes; admiten regex)
    clae6: tuple[int, ...]      # actividades CLAE de 6 dígitos
    ipc: Optional[str]          # capítulo del IPC (clave de IPC_CHAPTERS)


# El orden importa: gana el primero que coincide ("barberías" antes que "bares").
RUBROS: tuple[Rubro, ...] = (
    Rubro("Veterinarias", ("veterin",), (750000, 477470), "recreacion_cultura"),
    Rubro("Pet shops", ("pet shop", "petshop", "mascota", "forrajer"), (477470,), "recreacion_cultura"),
    Rubro("Peluquerías y barberías", ("peluquer", "barber", "coiffeur"), (960201,), "bienes_servicios_varios"),
    Rubro("Estética y spa", ("estetic", r"spa\b", "manicur", "depila", "belleza", "cosmetolog"), (960202, 960910), "bienes_servicios_varios"),
    Rubro("Heladerías", ("helad",), (561030,), "restaurantes_hoteles"),
    Rubro("Cafeterías y bares", ("cafe", r"bar(es)?\b", "cerveceri", r"pubs?\b"), (561014,), "restaurantes_hoteles"),
    Rubro("Restaurantes y comidas", ("restaur", "resto", "parrill", "pizzer", "comida", "sushi", "bodegon", "hamburgues",
                                     "empanad", "rotiser", "delivery"), (561011, 561013, 561019, 561020), "restaurantes_hoteles"),
    Rubro("Hoteles y alojamientos", ("hotel", "hostel", "hosteria", "hospedaje", "alojamiento", "cabana", "apart hotel"),
          (551021, 551022, 551023, 551090), "restaurantes_hoteles"),
    Rubro("Panaderías", ("panader", "confiter"), (472171, 107129), "alimentos_bebidas_no_alcoholicas"),
    Rubro("Carnicerías y pollerías", ("carnicer", "polleri", "granja"), (472130, 472140), "alimentos_bebidas_no_alcoholicas"),
    Rubro("Verdulerías", ("verduler", "fruteri"), (472160,), "alimentos_bebidas_no_alcoholicas"),
    Rubro("Supermercados y almacenes", ("supermerc", "autoservic", "almacen", "despensa", "minimerc", "mercadito"),
          (471120, 471130, 472120), "alimentos_bebidas_no_alcoholicas"),
    Rubro("Dietéticas", ("dietetic",), (472120,), "alimentos_bebidas_no_alcoholicas"),
    Rubro("Kioscos", ("kiosco", "kiosko", "polirrubro", "drugstore"), (471190,), "alimentos_bebidas_no_alcoholicas"),
    Rubro("Vinotecas y bebidas", ("vinotec", "bebida", "licorer"), (472200,), "bebidas_alcoholicas_tabaco"),
    Rubro("Ferreterías", ("ferreter",), (475230,), "equipamiento_mantenimientos_hogar"),
    Rubro("Pinturerías", ("pinturer",), (475240,), "vivienda_agua_electricidad_combustibles"),
    Rubro("Corralones y materiales", ("corralon", "materiales", "sanitari", "abertura", "ceramic"),
          (475290, 475210, 475250), "vivienda_agua_electricidad_combustibles"),
    Rubro("Cerrajerías", ("cerrajer",), (952910,), "vivienda_agua_electricidad_combustibles"),
    Rubro("Mueblerías y bazar", ("muebler", "mueble", "colchon", "decoracion", "bazar"), (475410, 475420, 475440),
          "equipamiento_mantenimientos_hogar"),
    Rubro("Electrodomésticos", ("electrodomest",), (475300,), "equipamiento_mantenimientos_hogar"),
    Rubro("Lavaderos de autos", ("lavadero de auto", "lavaauto", "lavacoche", "car wash"), (452101,), "transporte"),
    Rubro("Lavanderías", ("lavanderi", "lavadero", "tintoreri"), (960101, 960102), "prendas_vestir_calzado"),
    Rubro("Gomerías y neumáticos", ("neumat", "gomeri", "cubierta", "llanta"), (453210, 452210, 452220), "transporte"),
    Rubro("Talleres mecánicos", ("taller", "mecanic", "lubricentro", "alineacion", "chapist"), (452990, 452600, 452220), "transporte"),
    Rubro("Repuestos", ("repuesto", "autoparte"), (453291,), "transporte"),
    Rubro("Concesionarias", ("concesionari", "agencia de auto"), (451110, 451210), "transporte"),
    Rubro("Motos", (r"motos?\b", "motocicl"), (454010, 454020), "transporte"),
    Rubro("Estaciones de servicio", ("estacion de servicio", "combustible", "gnc"), (473000,), "transporte"),
    Rubro("Farmacias", ("farmac", "drogueri"), (477310,), "salud"),
    Rubro("Ópticas", ("optic",), (477410,), "salud"),
    Rubro("Odontología", ("odont", "dentist", "dental", "ortodonc"), (862200,), "salud"),
    Rubro("Laboratorios y diagnóstico", ("laboratorio", "diagnostic", "radiolog", "ecograf"), (863110, 863120), "salud"),
    Rubro("Kinesiología", ("kinesiol", "fisioterap", "rehabilit", "osteopat"), (869010,), "salud"),
    Rubro("Psicología y otras terapias", ("psicolog", "fonoaud", "nutricion", "psicoped"), (869090,), "salud"),
    Rubro("Médicos y clínicas", ("medic", "clinic", "consultori", "sanatori", "pediatr", "ginecolog", "dermatolog",
                                 "oftalm", "traumatolog", "cardiolog"), (862110, 862130), "salud"),
    Rubro("Gimnasios", ("gimnas", "gym", "pilates", "crossfit", "yoga", "fitness"), (931050, 854950), "recreacion_cultura"),
    Rubro("Canchas y clubes", ("cancha", "padel", "club"), (931020, 931010), "recreacion_cultura"),
    Rubro("Artículos deportivos", ("deport", "bicicleter"), (476310,), "recreacion_cultura"),
    Rubro("Inmobiliarias", ("inmobili", "bienes raices"), (682091, 682099), "vivienda_agua_electricidad_combustibles"),
    Rubro("Escuelas y jardines", ("escuela", "colegio", "jardin de infantes", "jardin maternal", "guarderi"),
          (851010, 851020, 852100), "educacion"),
    Rubro("Institutos e idiomas", ("idioma", "ingles", "instituto", "academia", "apoyo escolar"), (854910, 854990), "educacion"),
    Rubro("Librerías", ("librer", "papeler"), (476130, 476110), "recreacion_cultura"),
    Rubro("Jugueterías", ("juguet", "cotillon"), (476400,), "recreacion_cultura"),
    Rubro("Florerías y viveros", ("florer", "vivero"), (477440,), "recreacion_cultura"),
    Rubro("Fotografía", ("fotograf",), (742000, 477410), "recreacion_cultura"),
    Rubro("Agencias de viaje", ("agencia de viaje", "turismo"), (791100,), "recreacion_cultura"),
    Rubro("Ropa", ("ropa", "indumentaria", "boutique", "lenceri"), (477190, 477110, 477130, 477140), "prendas_vestir_calzado"),
    Rubro("Calzado", ("zapater", "calzado", "zapatill"), (477220, 477230), "prendas_vestir_calzado"),
    Rubro("Joyerías y relojerías", ("joyer", "relojer", "bijou"), (477420, 477430), "bienes_servicios_varios"),
    Rubro("Perfumerías", ("perfumer", "cosmetic"), (477320,), "bienes_servicios_varios"),
    Rubro("Celulares e informática", ("celular", "telefon", "computac", "informatic"), (474020, 474010, 951200), "comunicaciones"),
    Rubro("Contadores", ("contador", "contable", "contabil", "impositiv"), (692000,), "bienes_servicios_varios"),
    Rubro("Abogados y escribanías", ("abogad", "juridic", "escribani", "notari"), (691001, 691002), "bienes_servicios_varios"),
    Rubro("Seguros", ("seguro", "aseguradora"), (662020,), "bienes_servicios_varios"),
)

# Para la búsqueda de respaldo: comercio minorista, alojamiento y comida, y servicios (sin fábricas ni mayoristas).
_RETAIL_OR_SERVICE = ("45", "47", "55", "56", "68", "69", "73", "74", "75", "79", "85", "86", "87", "88", "93", "95", "96")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Mn").split())


def _matches(text: str, root: str) -> bool:
    return re.search(r"(?<![a-z])" + root, text) is not None


def find_rubro(sector: str) -> Optional[Rubro]:
    text = normalize(sector)
    for rubro in RUBROS:
        if any(_matches(text, root) for root in rubro.roots):
            return rubro
    return None


def _stems(sector: str) -> list[str]:
    out = []
    for word in normalize(sector).split():
        for stem in (word, word[:-1], word[:-2]):  # "ferreterias" -> "ferreteria", "talleres" -> "taller"
            if len(stem) >= 5 and stem not in out:
                out.append(stem)
    return out


def guess_activities(sector: str, activities: dict[int, str], limit: int = 4) -> list[int]:
    """Actividades de comercio o servicios cuya descripción menciona el rubro (respaldo, sin la tabla)."""
    stems = _stems(sector)
    if not stems:
        return []
    found = []
    for code, desc in sorted(activities.items()):
        if not str(code).zfill(6).startswith(_RETAIL_OR_SERVICE):
            continue
        text = normalize(desc)
        if any(_matches(text, re.escape(s)) for s in stems):
            found.append(code)
    return found[:limit]


def activities_for(sector: str, activities: dict[int, str]) -> tuple[Optional[Rubro], list[int]]:
    rubro = find_rubro(sector)
    if rubro:
        return rubro, [c for c in rubro.clae6 if c in activities] or list(rubro.clae6)
    return None, guess_activities(sector, activities)


def known_codes() -> Iterable[int]:
    return {c for r in RUBROS for c in r.clae6}
