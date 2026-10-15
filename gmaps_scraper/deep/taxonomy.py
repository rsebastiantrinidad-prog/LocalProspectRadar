"""Temas de problema para clasificar reseñas negativas de negocios locales.

Son temas de la experiencia del cliente (qué sale mal), no soluciones. Dentro de cada tema el modelo
agrega una etiqueta libre y corta con el problema concreto ("turno no respetado"); esas etiquetas se
unifican después y son lo que alimenta el análisis del sector.

Si se cambian los temas o las instrucciones hay que subir PROMPT_VERSION: las reseñas ya analizadas
con otra versión se vuelven a clasificar.
"""
from __future__ import annotations

from dataclasses import dataclass

PROMPT_VERSION = "v1"


@dataclass(frozen=True)
class Theme:
    code: int
    key: str
    title: str
    examples: str  # etiquetas de ejemplo: le muestran al modelo el nivel de detalle esperado


THEMES: tuple[Theme, ...] = (
    Theme(1, "trato", "Trato y atención", "personal grosero, no escuchan al cliente, burlas"),
    Theme(2, "espera", "Esperas y demoras", "espera de horas con turno, turno no respetado, demora en la guardia"),
    Theme(3, "organizacion", "Organización", "cierre sin aviso, sobreturnos, falta de personal, desorden en el local"),
    Theme(4, "precios", "Precios y cobros", "cobro mayor al presupuestado, recargo inesperado, precio abusivo"),
    Theme(5, "calidad", "Calidad del servicio o producto", "corte mal hecho, producto vencido, resultado distinto a lo prometido"),
    Theme(6, "negligencia", "Negligencia y profesionalismo", "diagnóstico equivocado, tratamiento sin estudios, daño causado"),
    Theme(7, "comunicacion", "Comunicación y disponibilidad", "nadie atiende el teléfono, no explican el tratamiento, información contradictoria"),
    Theme(8, "higiene", "Higiene e instalaciones", "local sucio, mal olor, instalaciones deterioradas"),
    Theme(9, "posventa", "Reclamos y posventa", "no cambian el producto, reclamo sin respuesta, no devuelven el dinero"),
    Theme(10, "honestidad", "Honestidad y confianza", "venta de servicios innecesarios, promesa incumplida, publicidad engañosa"),
    Theme(0, "otro", "Otro", ""),
)
THEME_BY_CODE = {t.code: t for t in THEMES}
# Dolores que se resuelven con herramientas digitales (turnos, WhatsApp, precios a la vista, reclamos). Trato,
# calidad, negligencia e higiene son de procesos internos: la tecnología ayuda poco. Igual que FAMILIES en el front.
SOLVABLE_THEMES = frozenset({"comunicacion", "espera", "organizacion", "precios", "honestidad", "posventa"})
VALID_CODES = frozenset(THEME_BY_CODE)

SYSTEM_PROMPT = "Analizás reseñas negativas de negocios locales (español rioplatense) para detectar los problemas de los clientes."

# Texto fijo del prompt: va antes de las reseñas. En el plan gratuito de Groq cada token cuenta contra el
# cupo por minuto en cada llamada (no hay caché de prompts), pero los ejemplos se pagan solos: sin ellos el
# modelo devuelve etiquetas genéricas ("calidad", "maltrato") que no sirven para analizar un sector.
INSTRUCTIONS = (
    "Temas (los ejemplos son orientativos: describí con tus palabras lo que pasó en cada reseña):\n"
    + "\n".join(f"{x.code} {x.key}: {x.examples}" for x in THEMES if x.code)
    + "\n0 otro."
    + """
Incluí TODOS los problemas distintos de cada reseña (normalmente 1 a 4), cada uno como [tema,"etiqueta",gravedad,[oraciones]]. La etiqueta cuenta qué pasó (2-5 palabras, minúsculas, sin comillas ni nombres propios) y no puede ser solo el nombre del tema. gravedad: 1 molestia, 2 serio, 3 muy grave (daño, estafa, riesgo). oraciones: números (máx 2). Desempate: no atender el teléfono o los mensajes es comunicacion; esperar mucho es espera; un diagnóstico o trabajo equivocado es negligencia o calidad; el trato grosero es trato. Solo lo que dice la reseña; sin problema concreto: [].
JSON: {"r":[[idReseña,[[tema,"etiqueta",gravedad,[oraciones]]]]]}"""
)
