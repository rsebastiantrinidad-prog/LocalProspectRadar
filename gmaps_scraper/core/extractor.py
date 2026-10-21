"""Selectores de DOM, navegación del feed de resultados y parseo del panel de detalle."""
from __future__ import annotations

import json
import logging
import random
import re
from dataclasses import dataclass
from typing import Callable, Iterator, Optional
from urllib.parse import quote_plus, unquote

from playwright.sync_api import Error as PlaywrightError, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from gmaps_scraper.config import (
    ACTION_DELAY_MS,
    DETAIL_STABLE_INTERVAL_MS,
    DETAIL_STABLE_READS,
    DETAIL_TIMEOUT_MS,
    MAPS_BASE_URL,
    MAPS_LANGUAGE,
    MAX_FEED_RESULTS,
    MAX_SCROLL_NUDGES,
    SCROLL_PAUSE_MS,
    SELECTOR_TIMEOUT_MS,
    STALE_SCROLLS_BEFORE_NUDGE,
)
from gmaps_scraper.core.browser import retry
from gmaps_scraper.core.grid import GeoPoint
from gmaps_scraper.core.reputation import read_reputation
from gmaps_scraper.models import Reputation
from gmaps_scraper.pipeline.deduplicator import extract_place_key

log = logging.getLogger(__name__)

FEED = 'div[role="feed"]'
CARD_LINK = f'{FEED} a[href*="/maps/place/"]'
TITLE = "h1.DUwDvf, h1.fontHeadlineLarge, h1.fontHeadlineSmall"
END_OF_LIST_TEXTS = ("Llegaste al final de la lista", "You've reached the end of the list")
CONSENT_BUTTONS = ("Rechazar todo", "Reject all", "Aceptar todo", "Accept all")

_COORDS_DATA_RE = re.compile(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)")
_COORDS_AT_RE = re.compile(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")
_PRIVATE_USE_RE = re.compile(r"[-]")

# Se ejecuta en el navegador: una sola ida y vuelta para leer todo el panel de detalle.
_PARSE_DETAIL_JS = """
() => {
  const title = document.querySelector('h1.DUwDvf, h1.fontHeadlineLarge, h1.fontHeadlineSmall');
  const root = (title && title.closest('[role="main"]')) || document;
  const q = (sel) => root.querySelector(sel);
  const text = (el) => el ? (el.innerText || el.textContent || '').trim() : null;
  const attr = (el, name) => el ? el.getAttribute(name) : null;
  const phoneEl = q('button[data-item-id^="phone"], a[data-item-id^="phone"], '
                  + 'button[data-tooltip*="teléfono" i], button[aria-label^="Teléfono"]');
  const addressEl = q('button[data-item-id="address"]');
  const ratingEl = q('span[role="img"][aria-label*="estrella" i], span[role="img"][aria-label*="star" i]');
  const reviewsEl = q('div.F7nice span[aria-label*="opiniones" i], div.F7nice span[aria-label*="reseña" i], '
                    + 'div.F7nice span[aria-label*="review" i]');
  const priceEl = q('span[aria-label^="Precio"], span[aria-label^="Price"]');
  const bodyText = text(root) || '';
  return {
    name: text(title),
    website: attr(q('a[data-item-id="authority"]'), 'href'),
    phone_id: attr(phoneEl, 'data-item-id'),
    phone_label: attr(phoneEl, 'aria-label'),
    phone_text: text(phoneEl),
    address_label: attr(addressEl, 'aria-label'),
    address_text: text(addressEl),
    category: text(q('button[jsaction*="category"]')),
    rating_label: attr(ratingEl, 'aria-label'),
    reviews_label: attr(reviewsEl, 'aria-label'),
    summary_text: text(q('div.F7nice')),
    price_label: attr(priceEl, 'aria-label'),
    price_text: text(priceEl),
    unclaimed: /Reclamar esta empresa|Claim this business/i.test(bodyText),
    // perfil de Maps: horarios cargados, pestaña "Acerca de" y enlaces de acción (reserva, pedido, menú)
    labels: [...root.querySelectorAll('button[aria-label], a[aria-label]')].map(e => e.getAttribute('aria-label') || ''),
    actions: [...root.querySelectorAll('[data-item-id^="action:"], [data-item-id="menu"]')]
      .map(e => (e.getAttribute('data-item-id') || '') + ' ' + (e.getAttribute('aria-label') || text(e) || '')),
  };
}
"""

# Cada tarjeta de la lista ya muestra el rating y la cantidad de reseñas ("4,6 estrellas 152 opiniones"):
# leerlo permite descartar negocios fuera del rango pedido sin abrir su ficha (que es lo lento).
_READ_CARDS_JS = """
(sel) => [...document.querySelectorAll(sel)].map(a => {
  const box = a.parentElement;
  const star = box && box.querySelector('span[role="img"][aria-label*="estrella" i], span[role="img"][aria-label*="star" i]');
  return {
    name: a.getAttribute('aria-label') || '',
    href: a.getAttribute('href') || '',
    rating_label: star ? star.getAttribute('aria-label') : null,
  };
})
"""


# Detención ordenada: main.py la reemplaza por un chequeo real (archivo de parada de la UI).
_should_stop: Callable[[], bool] = lambda: False


def set_stop_check(fn: Callable[[], bool]) -> None:
    global _should_stop
    _should_stop = fn


@dataclass
class Card:
    name: str
    href: str
    reviews: Optional[int] = None  # cantidad de reseñas que muestra la lista (None = no se pudo leer)
    rating: Optional[float] = None  # estrellas que muestra la lista


@dataclass
class RawPlace:
    name: str
    maps_url: str
    detected_category: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    raw_website: Optional[str] = None
    rating: Optional[float] = None
    reviews_count: int = 0
    price_level: Optional[str] = None
    is_claimed: bool = False
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    reputation: Optional[Reputation] = None
    maps_profile: Optional[dict] = None


# ---------------------------------------------------------------------------
# Parseo de texto (funciones puras, testeables sin navegador)
# ---------------------------------------------------------------------------

_HOURS_RE = re.compile(r"horario de atenci[oó]n|opening hours|\bhours\b", re.IGNORECASE)
_BOOKING_RE = re.compile(r"reserva|turno|\bbook|appointment|\bcita", re.IGNORECASE)
_ORDER_RE = re.compile(r"pedido|pedir|\border|delivery", re.IGNORECASE)
_MENU_RE = re.compile(r"\bmen[uú]\b|^menu ", re.IGNORECASE)


def parse_maps_profile(data: dict) -> Optional[dict]:
    """Qué tan completo está el perfil de Maps, con lo que ve un visitante sin sesión (verificado en vivo):
    horarios (cada día dice "Copiar el horario de atención"), pestaña "Acerca de" y enlaces de reserva, pedido o menú.
    Si la ficha no trajo etiquetas (página rara), None: no se sabe."""
    labels = [label for label in (data.get("labels") or []) if label]
    if not labels:
        return None
    actions = [a for a in (data.get("actions") or []) if a and a.strip()]
    action_text = " | ".join(actions + [label for label in labels if "vínculo" in label.lower() or "link" in label.lower()])
    return {
        "hours": any(_HOURS_RE.search(label) for label in labels),
        "about": any(label.lower().startswith(("acerca de", "about")) for label in labels),
        "booking": bool(_BOOKING_RE.search(action_text)),
        "order": bool(_ORDER_RE.search(action_text)),
        "menu": bool(_MENU_RE.search(action_text)) or any(a.startswith("menu") for a in actions),
    }

def _clean(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = _PRIVATE_USE_RE.sub("", value).strip()
    return value or None


def _strip_prefix(value: Optional[str], prefixes: tuple[str, ...]) -> Optional[str]:
    value = _clean(value)
    if value is None:
        return None
    for prefix in prefixes:
        if value.lower().startswith(prefix.lower()):
            return _clean(value[len(prefix):].lstrip(" :"))
    return value


def parse_phone(phone_id: Optional[str], label: Optional[str], text: Optional[str]) -> Optional[str]:
    """Prioriza `data-item-id="phone:tel:+54..."`; fallback a aria-label o texto visible."""
    if phone_id and "tel:" in phone_id:
        number = phone_id.split("tel:", 1)[1].strip()
        if number:
            return number
    for candidate in (label, text):
        value = _strip_prefix(candidate, ("Teléfono", "Phone", "Llamar al teléfono"))
        if value:
            value = re.sub(r"[^\d+()\-\s]", "", value).strip()
            if len(re.sub(r"\D", "", value)) >= 6:
                return value
    return None


def parse_rating(label: Optional[str], summary: Optional[str]) -> Optional[float]:
    for source, pattern in ((label, r"(\d+(?:[.,]\d+)?)"), (summary, r"^\s*(\d(?:[.,]\d)?)")):
        if source:
            match = re.search(pattern, source)
            if match:
                value = float(match.group(1).replace(",", "."))
                if 0 <= value <= 5:
                    return value
    return None


def parse_reviews(label: Optional[str], summary: Optional[str]) -> int:
    if label:
        digits = re.sub(r"\D", "", label)
        if digits:
            return int(digits)
    if summary:
        match = re.search(r"\(([\d.,\s ]+)\)", summary)
        if match:
            digits = re.sub(r"\D", "", match.group(1))
            if digits:
                return int(digits)
    return 0


_CARD_REVIEWS_RE = re.compile(r"(\d[\d.,\s\u00a0]*)\s*(?:opini|reseñ|review)", re.IGNORECASE)


def parse_card_reviews(label: Optional[str]) -> Optional[int]:
    """Cantidad de reseñas en la etiqueta de una tarjeta de la lista ("4,6 estrellas 1.234 opiniones").
    No sirve juntar todos los dígitos (daría 461234): se toma el número que precede a "opiniones"/"reseñas"."""
    match = _CARD_REVIEWS_RE.search(label or "")
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(1))
    return int(digits) if digits else None


def parse_price(label: Optional[str], text: Optional[str]) -> Optional[str]:
    text = _clean(text)
    if text and "$" in text:
        return text
    return _strip_prefix(label, ("Precio", "Price"))


def parse_coords(*urls: Optional[str]) -> tuple[Optional[float], Optional[float]]:
    """Prefiere las coordenadas exactas del lugar (!3d/!4d) sobre el centro del mapa (@lat,lon)."""
    for regex in (_COORDS_DATA_RE, _COORDS_AT_RE):
        for url in urls:
            if url:
                match = regex.search(unquote(url))
                if match:
                    return float(match.group(1)), float(match.group(2))
    return None, None


def build_raw_place(data: dict, maps_url: str, fallback_name: str = "", page_url: str = "") -> Optional[RawPlace]:
    name = _clean(data.get("name")) or _clean(fallback_name)
    if not name:
        return None
    lat, lon = parse_coords(maps_url, page_url)
    return RawPlace(
        name=name,
        maps_url=maps_url,
        detected_category=_clean(data.get("category")),
        address=_strip_prefix(data.get("address_label"), ("Dirección", "Address")) or _clean(data.get("address_text")),
        phone=parse_phone(data.get("phone_id"), data.get("phone_label"), data.get("phone_text")),
        raw_website=_clean(data.get("website")),
        rating=parse_rating(data.get("rating_label"), data.get("summary_text")),
        reviews_count=parse_reviews(data.get("reviews_label"), data.get("summary_text")),
        price_level=parse_price(data.get("price_label"), data.get("price_text")),
        is_claimed=not data.get("unclaimed", False),
        latitude=lat,
        longitude=lon,
        maps_profile=parse_maps_profile(data),
    )


# ---------------------------------------------------------------------------
# Navegación
# ---------------------------------------------------------------------------

def _pause(page: Page) -> None:
    page.wait_for_timeout(random.randint(*ACTION_DELAY_MS))


def handle_consent(page: Page) -> bool:
    """Cierra el diálogo de cookies de Google si aparece (prioriza 'Rechazar todo')."""
    if "consent." not in page.url and page.locator('form[action*="consent"]').count() == 0:
        return False
    for label in CONSENT_BUTTONS:
        button = page.get_by_role("button", name=label)
        if button.count():
            button.first.click()
            page.wait_for_load_state("domcontentloaded")
            log.info("Diálogo de consentimiento cerrado ('%s')", label)
            return True
    log.warning("Se detectó diálogo de consentimiento pero no se encontró el botón")
    return False


def _goto(page: Page, url: str) -> None:
    retry(lambda: page.goto(url, wait_until="domcontentloaded"), label=f"goto {url}")
    handle_consent(page)


def open_search(page: Page, url: str) -> str:
    """Abre una búsqueda. Devuelve 'feed' (lista), 'place' (resultado único) o 'empty'."""
    _goto(page, url)
    try:
        page.wait_for_selector(f"{FEED}, {TITLE}", timeout=SELECTOR_TIMEOUT_MS)
    except PlaywrightTimeout:
        return "empty"
    return "feed" if page.locator(FEED).count() else "place"


def resolve_location(page: Page, location: str) -> Optional[GeoPoint]:
    """Geocodifica un texto ('Palermo, Buenos Aires') leyendo las coordenadas de la URL de Maps."""
    _goto(page, f"{MAPS_BASE_URL}/search/{quote_plus(location)}?hl={MAPS_LANGUAGE}")
    try:
        page.wait_for_url(re.compile(r"/maps/place/.*@-?\d"), timeout=SELECTOR_TIMEOUT_MS)
    except PlaywrightTimeout:
        log.warning("Maps no devolvió una ficha para '%s'; se usa el centro del mapa", location)
    match = _COORDS_AT_RE.search(page.url)
    return GeoPoint(float(match.group(1)), float(match.group(2))) if match else None


def _end_of_list(page: Page) -> bool:
    text = page.locator(FEED).first.inner_text()
    return any(marker in text for marker in END_OF_LIST_TEXTS)


def _card_count(page: Page) -> int:
    return page.locator(CARD_LINK).count()


def scroll_feed(page: Page, target: int) -> tuple[int, bool]:
    """Scrollea el feed hasta tener `target` tarjetas. Devuelve (cantidad, se_agotó_la_lista)."""
    feed = page.locator(FEED).first
    last_count, stale, nudges = -1, 0, 0
    while True:
        count = _card_count(page)
        if _should_stop():
            return count, True
        if count >= target:
            return count, False
        if _end_of_list(page):
            return count, True
        if count == last_count:
            stale += 1
            if stale >= STALE_SCROLLS_BEFORE_NUDGE:
                if nudges >= MAX_SCROLL_NUDGES:
                    log.info("El feed dejó de crecer en %d tarjetas", count)
                    return count, True
                # Deadlock: mini scroll hacia arriba para re-disparar la carga perezosa.
                feed.evaluate("el => el.scrollBy(0, -800)")
                page.wait_for_timeout(SCROLL_PAUSE_MS // 2)
                nudges += 1
                stale = 0
        else:
            stale = 0
            log.info("Cargando resultados: %d tarjetas", count)
        last_count = count
        feed.evaluate("el => el.scrollTo(0, el.scrollHeight)")
        page.wait_for_timeout(SCROLL_PAUSE_MS)


def _read_cards(page: Page) -> list[Card]:
    seen: set[str] = set()
    cards = []
    for item in page.evaluate(_READ_CARDS_JS, CARD_LINK):
        href = item["href"]
        if href and href not in seen:
            seen.add(href)
            label = item.get("rating_label")
            cards.append(Card(name=item["name"], href=href, reviews=parse_card_reviews(label),
                              rating=parse_rating(label, None) if label else None))
    return cards


AreaFilter = Callable[[float, float], bool]


def card_in_area(card: Card, in_area: Optional[AreaFilter]) -> bool:
    """Usa las coordenadas que trae el href de la tarjeta; sin coordenadas se acepta y se valida después."""
    if in_area is None:
        return True
    lat, lon = parse_coords(card.href)
    return lat is None or in_area(lat, lon)


def collect_new_cards(
    page: Page, want: int, is_known: Callable[[str], bool], in_area: Optional[AreaFilter] = None,
    accept: Optional[Callable[[Card], bool]] = None,
) -> list[Card]:
    """Scrollea hasta reunir `want` tarjetas no vistas, dentro de la zona y aceptadas por `accept` (por ejemplo,
    en el rango de reseñas pedido), o hasta agotar la lista.

    Maps completa la lista con negocios fuera del mapa visible cuando hay pocos cerca, por eso
    las tarjetas fuera de la zona se descartan antes de abrirlas.
    """
    target = min(want, MAX_FEED_RESULTS)
    while True:
        total, exhausted = scroll_feed(page, target)
        fresh = [c for c in _read_cards(page) if not is_known(c.href)]
        inside = [c for c in fresh if card_in_area(c, in_area)]
        wanted = [c for c in inside if accept is None or accept(c)]
        if len(wanted) >= want or exhausted or target >= MAX_FEED_RESULTS:
            if outside := len(fresh) - len(inside):
                log.info("%d negocios fuera de la zona descartados", outside)
            if off_range := len(inside) - len(wanted):
                log.info("%d negocios fuera del rango pedido (reseñas o estrellas) descartados sin abrir su ficha", off_range)
            return wanted[:want]
        target = min(MAX_FEED_RESULTS, total + (want - len(wanted)))


def _wait_for_detail(page: Page, card: Card) -> None:
    key = extract_place_key(card.href)
    if key and key.startswith("0x"):  # solo el feature id es confiable dentro de location.href
        page.wait_for_function(
            "key => { try { return decodeURIComponent(location.href).toLowerCase().includes(key); } catch (e) { return false; } }",
            arg=key.lower(),
            timeout=DETAIL_TIMEOUT_MS,
        )
    page.wait_for_selector(TITLE, timeout=DETAIL_TIMEOUT_MS)
    if card.name:
        try:  # el h1 puede tardar un instante en reflejar la nueva ficha
            page.wait_for_function(
                f"name => {{ const h = document.querySelector({json.dumps(TITLE)}); "
                "return h && h.innerText.trim() === name; }",
                arg=card.name.strip(),
                timeout=2_000,
            )
        except PlaywrightTimeout:
            pass
    try:  # los botones de contacto se renderizan después del título
        page.wait_for_selector('button[data-item-id="address"], a[data-item-id="authority"]', timeout=2_000)
    except PlaywrightTimeout:
        pass


def _parse_current_detail(page: Page, maps_url: str, fallback_name: str) -> Optional[RawPlace]:
    # El panel se completa de a partes (web, reseñas...): se relee hasta que dos lecturas coincidan.
    data = page.evaluate(_PARSE_DETAIL_JS)
    for _ in range(DETAIL_STABLE_READS):
        page.wait_for_timeout(DETAIL_STABLE_INTERVAL_MS)
        again = page.evaluate(_PARSE_DETAIL_JS)
        if again == data:
            break
        data = again
    return build_raw_place(data, maps_url=maps_url, fallback_name=fallback_name, page_url=page.url)


def _attach_reputation(page: Page, place: Optional[RawPlace]) -> None:
    """Lee la reputación de la ficha abierta en `page`; un fallo acá no descarta el negocio."""
    if place is None:
        return
    try:
        place.reputation = read_reputation(page, place.reviews_count)
    except (PlaywrightTimeout, PlaywrightError) as exc:
        log.warning("No se pudo leer la reputación de '%s': %s", place.name, exc)


def _open_in_new_tab(page: Page, card: Card, with_reputation: bool = False) -> Optional[RawPlace]:
    tab = page.context.new_page()
    try:
        _goto(tab, card.href)
        _wait_for_detail(tab, card)
        place = _parse_current_detail(tab, card.href, card.name)
        if with_reputation:
            _attach_reputation(tab, place)
        return place
    finally:
        tab.close()


def open_card(page: Page, card: Card, with_reputation: bool = False) -> Optional[RawPlace]:
    """Click en la tarjeta para abrir el panel lateral; si falla, abre la ficha en otra pestaña."""
    link = page.locator(f"{FEED} a[href={json.dumps(card.href, ensure_ascii=False)}]").first

    def click_and_wait() -> None:
        link.scroll_into_view_if_needed(timeout=DETAIL_TIMEOUT_MS)
        link.click(timeout=DETAIL_TIMEOUT_MS)
        _wait_for_detail(page, card)

    try:
        retry(click_and_wait, label=f"abrir '{card.name}'")
        place = _parse_current_detail(page, card.href, card.name)
    except (PlaywrightTimeout, PlaywrightError) as exc:
        log.warning("No se pudo abrir '%s' desde el feed (%s); reintentando en pestaña nueva", card.name, exc)
    else:
        if with_reputation:
            _attach_reputation(page, place)
        return place
    try:
        return _open_in_new_tab(page, card, with_reputation)
    except (PlaywrightTimeout, PlaywrightError) as exc:
        log.error("Se descarta '%s': %s", card.name, exc)
        return None


def scrape_search(
    page: Page, url: str, want: int, is_known: Callable[[str], bool], in_area: Optional[AreaFilter] = None,
    with_reputation: bool = False, accept_card: Optional[Callable[[Card], bool]] = None,
) -> Iterator[RawPlace]:
    """Abre una URL de búsqueda y va emitiendo los lugares nuevos (y dentro de la zona) que encuentra."""
    kind = open_search(page, url)
    if kind == "empty":
        log.info("Sin resultados: %s", url)
        return
    if kind == "place":  # Maps redirigió directo a una ficha única
        place = _parse_current_detail(page, page.url, "")
        if place and not is_known(page.url):
            if with_reputation:
                _attach_reputation(page, place)
            yield place
        return

    cards = collect_new_cards(page, want, is_known, in_area, accept_card)
    log.info("%d tarjetas nuevas para procesar", len(cards))
    for i, card in enumerate(cards, start=1):
        if _should_stop():
            return
        log.info("Abriendo ficha %d/%d: %s", i, len(cards), card.name)
        place = open_card(page, card, with_reputation)
        if place:
            yield place
        _pause(page)


def import_single_place(page: Page, url: str, with_reputation: bool = True) -> Optional[RawPlace]:
    """Agrega un negocio puntual a partir de su link de Maps, sin pasar por una búsqueda: el que identifica
    el usuario por fuera del radar (una recomendación, por ejemplo) y pega el link de su ficha.

    Acepta tanto el link de una ficha (lo normal: Maps redirige directo ahí) como uno de búsqueda que
    resuelva a una lista (se toma el primer resultado)."""
    kind = open_search(page, url)
    if kind == "empty":
        log.info("Esa ficha no se pudo leer: %s", url)
        return None
    if kind == "feed":  # el link no era de una ficha única: se toma el primer resultado de la lista
        cards = collect_new_cards(page, 1, lambda _href: False)
        if not cards:
            return None
        return open_card(page, cards[0], with_reputation)
    place = _parse_current_detail(page, page.url, "")  # Maps ya redirigió a la ficha
    if with_reputation:
        _attach_reputation(page, place)
    return place
