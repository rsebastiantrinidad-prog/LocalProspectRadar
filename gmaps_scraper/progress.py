"""Traduce la salida de log de la CLI de búsqueda a eventos de progreso estructurados.

La CLI escribe líneas como `10:21:49 INFO    gmaps_scraper: [3/35] peluquerias · https://...`.
`RunProgress` las consume de a una y mantiene el estado (fase, búsqueda actual, ficha en curso,
avisos) y el registro de actividad en lenguaje simple. No depende de Playwright ni de la base,
así que se prueba solo con texto.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

LINE_RE = re.compile(r"^(\d{2}:\d{2}:\d{2}) (\w+)\s+\S+: (.*)$")
SEARCH_RE = re.compile(r"^\[(\d+)/(\d+)\] (?:(.+?) · )?(\S+)$")
PLAN_RE = re.compile(r"^(\d+) rubro\(s\) × (\d+) punto\(s\) = (\d+) búsqueda")
RUN_RE = re.compile(r"^Búsqueda #(\d+) creada · zona: (.*)$")
LOADING_RE = re.compile(r"^Cargando resultados: (\d+) tarjetas")
CARDS_RE = re.compile(r"^(\d+) tarjetas nuevas para procesar")
CARD_RE = re.compile(r"^Abriendo ficha (\d+)/(\d+): (.*)$")
OUTSIDE_RE = re.compile(r"^(\d+) negocios fuera de la zona descartados")
OFF_RANGE_RE = re.compile(r"^(\d+) negocios fuera del rango pedido")
ZONE_RE = re.compile(r"^Filtro de zona: (.*)$")
SAVED_RE = re.compile(r"\+ (.+?)\s+score=\s*(\d+)\s+web=(\S+)\s+reseñas=(\d+)")
CATEGORY_DONE_RE = re.compile(r"^Rubro '(.+)': (\d+) leads nuevos")

WEB_LABELS = {
    "none": "Sin web",
    "social_media": "Solo redes",
    "aggregator": "Agregador",
    "custom_domain": "Dominio propio",
}
MAX_ACTIVITY = 200


@dataclass
class RunProgress:
    phase: str = "Iniciando…"
    problems: int = 0
    search_current: int = 0
    search_total: int = 0
    cards_current: int = 0
    cards_total: int = 0
    category: Optional[str] = None
    stopping: bool = False
    activity: list[dict] = field(default_factory=list)

    def feed(self, line: str) -> list[dict]:
        """Procesa una línea de log y devuelve los eventos de actividad nuevos (0 o 1)."""
        m = LINE_RE.match(line.rstrip("\r\n"))
        if not m:
            return []
        ts, level, msg = m.groups()
        ev = self._interpret(ts, level, msg)
        if ev is None:
            return []
        self.activity.append(ev)
        del self.activity[:-MAX_ACTIVITY]
        return [ev]

    def _interpret(self, ts: str, level: str, msg: str) -> Optional[dict]:
        def event(kind: str, text: str, **extra) -> dict:
            return {"ts": ts, "kind": kind, "text": text, **extra}

        if level in ("WARNING", "ERROR", "CRITICAL"):
            self.problems += 1
            return event("warning", msg[:200], level=level)
        if msg.startswith("Log detallado"):
            self.phase = "Abriendo el navegador…"
            return event("browser", "Iniciando el navegador")
        if g := RUN_RE.match(msg):
            self.phase = "Navegador listo"
            return event("ready", f"Navegador listo · búsqueda #{g.group(1)} · {g.group(2)}")
        if g := PLAN_RE.match(msg):
            return event("plan", f"Plan: {g.group(1)} rubro(s) × {g.group(2)} punto(s) = {g.group(3)} búsquedas")
        if g := ZONE_RE.match(msg):
            return event("zone", f"Solo se guardan negocios dentro de la zona ({g.group(1)})")
        if g := SEARCH_RE.match(msg):
            k, total = int(g.group(1)), int(g.group(2))
            self.search_current, self.search_total = k, total
            self.category = g.group(3)
            self.cards_current = self.cards_total = 0
            label = f"«{g.group(3)}»" if g.group(3) else "la zona"
            self.phase = f"Buscando {label} · búsqueda {k}/{total}"
            return event("search", f"Búsqueda {k}/{total}: {label}", current=k, total=total)
        if g := LOADING_RE.match(msg):
            self.phase = f"Cargando resultados de {self.category or 'la búsqueda'}: {g.group(1)} negocios…"
            return None
        if g := OUTSIDE_RE.match(msg):
            return event("outside", f"{g.group(1)} negocios fuera de la zona descartados", count=int(g.group(1)))
        if g := OFF_RANGE_RE.match(msg):
            return event("outside", f"{g.group(1)} negocios fuera del rango de reseñas o estrellas descartados", count=int(g.group(1)))
        if g := CARDS_RE.match(msg):
            self.cards_total = int(g.group(1))
            self.cards_current = 0
            return event("cards", f"{g.group(1)} negocios nuevos para revisar", count=int(g.group(1)))
        if g := CARD_RE.match(msg):
            self.cards_current, self.cards_total = int(g.group(1)), int(g.group(2))
            self.phase = f"Leyendo ficha {g.group(1)}/{g.group(2)}: {g.group(3)[:50]}"
            return None
        if g := SAVED_RE.search(msg):
            name, score, web, reviews = g.group(1).strip(), int(g.group(2)), g.group(3), int(g.group(4))
            return event(
                "result", f"{name} · score {score} · {WEB_LABELS.get(web, web)}",
                name=name, score=score, website_type=web, reviews=reviews,
            )
        if g := CATEGORY_DONE_RE.match(msg):
            return event("category", f"Rubro «{g.group(1)}» terminado: {g.group(2)} leads", count=int(g.group(2)))
        if msg.startswith("Sin resultados"):
            return event("empty", "Sin resultados en esta búsqueda")
        if msg.startswith("Búsqueda detenida por el usuario"):
            self.phase = "Deteniendo…"
            return event("stop", "Búsqueda detenida: se conservan los resultados encontrados")
        if msg.startswith("Resumen:"):
            self.phase = "Terminando…"
        return None

    def snapshot(self) -> dict:
        """Estado actual, listo para serializar (no incluye el registro de actividad)."""
        return {
            "phase": self.phase,
            "problems": self.problems,
            "stopping": self.stopping,
            "category": self.category,
            "search": {"current": self.search_current, "total": self.search_total},
            "cards": {"current": self.cards_current, "total": self.cards_total},
        }
