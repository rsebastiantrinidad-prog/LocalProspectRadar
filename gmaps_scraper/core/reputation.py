"""Lectura de la reputación de un negocio en Maps: histograma de estrellas, temas y reseñas visibles.

Solo lee lo que Maps muestra a un visitante anónimo (sin iniciar sesión): el histograma completo,
hasta 10 temas con su cantidad y las pocas reseñas de muestra. Ordenar, buscar o pedir más reseñas
exige una cuenta y NO se intenta; para leer reseñas completas se usa un proveedor externo.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from gmaps_scraper.config import REPUTATION_TAB_TIMEOUT_MS, REPUTATION_TIMEOUT_MS
from gmaps_scraper.models import Reputation, SampleReview

log = logging.getLogger(__name__)

TAB_RE = re.compile(r"Opiniones|Reseñas|Reviews")
REVIEW_SELECTOR = "div[data-review-id][aria-label]"
MAX_REVIEW_CHARS = 1200
NOISE_TOPICS = frozenset({
    "una", "uno", "un", "te", "me", "se", "mi", "su", "la", "el", "lo", "de", "que", "y", "en", "muy", "mas", "más",
})

_HIST_RE = re.compile(r"^(\d)\s+estrellas?,\s*([\d.,\s]+)", re.IGNORECASE)
_TOPIC_RE = re.compile(r"^Se menciona\s+(.+?)\s+en\s+([\d.,\s]+)", re.IGNORECASE)
_STARS_RE = re.compile(r"(\d)\s+estrellas?", re.IGNORECASE)

# Se ejecuta en el navegador: una sola ida y vuelta. Devuelve textos crudos; el parseo se hace en Python.
_READ_JS = """() => {
  const labels = [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label') || '');
  const reviews = [...document.querySelectorAll('div[data-review-id][aria-label]')].map(e => {
    const stars = e.querySelector('[role="img"][aria-label*="estrella"], [role="img"][aria-label*="star"]');
    const text = e.querySelector('.wiI7pd'), date = e.querySelector('.rsqaWe');
    return {
      stars_label: stars ? stars.getAttribute('aria-label') : null,
      date: date ? date.innerText : null,
      text: text ? text.innerText : null,
      owner_replied: !!e.querySelector('.CDe7pd') || /Respuesta del propietario/i.test(e.innerText),
    };
  });
  return {
    hist_labels: labels.filter(t => /^\\d\\s+estrellas?,/i.test(t.replace(/\\u00a0/g, ' '))),
    topic_labels: labels.filter(t => t.startsWith('Se menciona')),
    reviews,
  };
}"""

_EXPAND_JS = """() => document.querySelectorAll(
  'div[data-review-id][aria-label] button.w8nwRe, div[data-review-id][aria-label] button[aria-label*="Ver más"]'
).forEach(b => b.click())"""


# ---------------------------------------------------------------------------
# Parseo (funciones puras, testeables sin navegador)
# ---------------------------------------------------------------------------

def _to_int(value: str) -> int:
    digits = re.sub(r"\D", "", value)
    return int(digits) if digits else 0


def parse_histogram(labels: list[str]) -> dict[int, int]:
    """['5 estrellas, 1,025 opiniones', ...] -> {5: 1025, ...}"""
    stars: dict[int, int] = {}
    for label in labels:
        m = _HIST_RE.match(label.replace(" ", " ").strip())
        if m and 1 <= int(m.group(1)) <= 5:
            stars[int(m.group(1))] = _to_int(m.group(2))
    return stars


def parse_topics(labels: list[str]) -> list[tuple[str, int]]:
    """['Se menciona plata en 14 opiniones', ...] -> [('plata', 14), ...] sin palabras vacías."""
    topics: list[tuple[str, int]] = []
    for label in labels:
        m = _TOPIC_RE.match(label.replace(" ", " ").strip())
        if not m:
            continue
        topic = m.group(1).strip()
        if topic.lower() in NOISE_TOPICS or len(topic) < 3:
            continue
        topics.append((topic, _to_int(m.group(2))))
    return topics


def parse_stars(label: Optional[str]) -> Optional[int]:
    m = _STARS_RE.search((label or "").replace(" ", " "))
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 5 else None


def clean_text(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    text = re.sub(r"[-]", "", text)  # íconos de la fuente de Maps
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:MAX_REVIEW_CHARS] or None


def build_reputation(raw: dict) -> Reputation:
    reviews = [
        SampleReview(
            stars=parse_stars(r.get("stars_label")),
            date=clean_text(r.get("date")),
            text=clean_text(r.get("text")),
            owner_replied=bool(r.get("owner_replied")),
        )
        for r in raw.get("reviews", [])
    ]
    return Reputation(
        stars=parse_histogram(raw.get("hist_labels", [])),
        topics=parse_topics(raw.get("topic_labels", [])),
        reviews=reviews,
    )


# ---------------------------------------------------------------------------
# Lectura con el navegador
# ---------------------------------------------------------------------------

def read_reputation(page: Page, reviews_count: Optional[int] = None) -> Optional[Reputation]:
    """Abre la pestaña de opiniones de la ficha actual y lee el histograma, los temas y las reseñas visibles.

    Un negocio sin reseñas devuelve una reputación vacía sin esperar nada. Devuelve None si tiene
    reseñas pero la pestaña no aparece. `reviews_count` (el total que muestra la ficha) también sirve
    para detectar lecturas inconsistentes y dejar un aviso en el log.
    """
    if reviews_count == 0:
        return Reputation()  # sin reseñas no hay pestaña que esperar
    tab = page.locator('[role="tab"]').filter(has_text=TAB_RE)
    try:  # la barra de pestañas se dibuja un instante después del resto de la ficha
        tab.first.wait_for(state="visible", timeout=REPUTATION_TAB_TIMEOUT_MS)
    except PlaywrightTimeout:
        return None
    tab.first.click()
    try:
        page.wait_for_selector(REVIEW_SELECTOR, timeout=REPUTATION_TIMEOUT_MS)
    except PlaywrightTimeout:
        pass  # negocios sin reseñas: se lee igual el histograma vacío
    page.wait_for_timeout(500)
    page.evaluate(_EXPAND_JS)  # "Ver más" dentro de cada reseña: texto completo
    page.wait_for_timeout(300)

    rep = build_reputation(page.evaluate(_READ_JS))
    if not rep.total and reviews_count:  # el histograma puede tardar en dibujarse: una segunda lectura
        page.wait_for_timeout(1_200)
        rep = build_reputation(page.evaluate(_READ_JS))
    if reviews_count and rep.total and abs(rep.total - reviews_count) > max(5, reviews_count * 0.1):
        log.warning("Reputación inconsistente: el histograma suma %d y la ficha dice %d reseñas", rep.total, reviews_count)
    return rep
