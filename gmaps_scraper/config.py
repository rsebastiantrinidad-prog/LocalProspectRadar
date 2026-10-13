"""Configuración global del scraper."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "leads.db"

# --- Logs ---
LOG_DIR = BASE_DIR / "logs"
RUNS_DIR = LOG_DIR / "runs"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
LOG_MAX_BYTES = 2_000_000
LOG_BACKUP_COUNT = 5

# --- Google Maps ---
MAPS_BASE_URL = "https://www.google.com/maps"
MAPS_LANGUAGE = "es-419"
DEFAULT_ZOOM = 15
MAX_FEED_RESULTS = 120  # Maps no muestra más de ~120 resultados por búsqueda

# --- Grid search ---
GRID_STEP_KM = 1.2

# --- Navegador ---
LOCALE = "es-AR"
TIMEZONE = "America/Argentina/Buenos_Aires"
ACCEPT_LANGUAGE = "es-AR,es;q=0.9,en;q=0.6"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)
VIEWPORT = {"width": 1280, "height": 800}
BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font"})

# --- Timeouts (ms) ---
NAVIGATION_TIMEOUT_MS = 45_000
SELECTOR_TIMEOUT_MS = 15_000
DETAIL_TIMEOUT_MS = 8_000
DETAIL_STABLE_INTERVAL_MS = 600  # pausa entre lecturas del panel hasta que se estabilice
DETAIL_STABLE_READS = 5
REPUTATION_TIMEOUT_MS = 6_000  # espera de las reseñas al abrir la pestaña de opiniones
REPUTATION_TAB_TIMEOUT_MS = 5_000  # espera de la pestaña misma: aparece un instante después de la ficha
SCROLL_PAUSE_MS = 1_500

# --- Resiliencia ---
STALE_SCROLLS_BEFORE_NUDGE = 3  # scrolls sin elementos nuevos antes del "mini scroll" hacia arriba
MAX_SCROLL_NUDGES = 3
MAX_RETRIES = 3
RETRY_BACKOFF_S = 2.0
ACTION_DELAY_MS = (400, 1_200)  # pausa aleatoria entre aperturas de fichas

# --- Clasificación de dominios ---
# Se comparan contra el hostname (incluye subdominios: api.whatsapp.com -> whatsapp.com).
SOCIAL_DOMAINS = frozenset({
    "facebook.com", "fb.com", "fb.me", "m.me",
    "instagram.com", "instagr.am",
    "tiktok.com",
    "wa.me", "wa.link", "whatsapp.com",
    "linktr.ee", "beacons.ai", "taplink.cc", "bio.link",
    "youtube.com", "youtu.be",
    "twitter.com", "x.com",
    "linkedin.com",
})

# Se comparan contra la etiqueta de dominio registrado sin TLD (pedidosya.com, pedidosya.com.ar, ...).
AGGREGATOR_BRANDS = frozenset({
    "pedidosya", "rappi", "tripadvisor", "booking", "paginasamarillas",
    "doctoralia", "ubereats", "glovoapp",
})

# Subdominios gratuitos de constructores web, tiendas y apps de turnos (ej. minegocio.wixsite.com):
# el negocio no tiene dominio propio, así que se tratan como AGGREGATOR. Solo aplica a subdominios,
# no al sitio raíz de la plataforma.
PLATFORM_HOSTS = frozenset({
    "wixsite.com", "wix.com", "weebly.com", "webnode.page", "webnode.com.ar", "jimdosite.com", "jimdo.com",
    "wordpress.com", "blogspot.com", "mobirisesite.com", "carrd.co", "godaddysites.com", "square.site",
    "vercel.app", "netlify.app", "github.io", "pages.dev", "web.app", "firebaseapp.com", "glitch.me",
    "business.site", "negocio.site", "mitiendanube.com", "empretienda.com.ar", "mercadoshops.com.ar",
    "myshopify.com", "cloxsy.com", "agendapro.com", "reservio.com", "setmore.com", "simplybook.me",
    "linkin.bio", "my.canva.site", "canva.site", "framer.website", "notion.site",
})
# Hosts de plataforma donde el negocio vive en una ruta (sites.google.com/view/negocio).
PLATFORM_PATH_HOSTS = frozenset({"sites.google.com", "google.com", "g.page", "goo.gl", "maps.app.goo.gl"})

# Rubros que se recorren cuando no se indica ninguno: comercios y servicios locales donde
# es habitual no tener web propia.
DEFAULT_CATEGORIES = (
    "peluquerias", "barberias", "centros de estetica", "manicuria", "gimnasios",
    "veterinarias", "pet shops", "odontologos", "kinesiologos", "nutricionistas",
    "restaurantes", "cafeterias", "panaderias", "heladerias", "pizzerias",
    "rotiserias", "verdulerias", "carnicerias", "almacenes", "dietéticas",
    "ferreterias", "talleres mecanicos", "gomerias", "lavaderos de autos", "cerrajerias",
    "tiendas de ropa", "zapaterias", "opticas", "librerias", "floristerias",
    "lavanderias", "mueblerias", "vidrierias", "electricistas", "fotografos",
)

# --- Análisis profundo ---
DEEP_DB_PATH = BASE_DIR / "data" / "deep.db"
