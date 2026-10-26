"""Contratos de entrada y salida de la API."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from gmaps_scraper.config import DEFAULT_ZOOM, GRID_STEP_KM
from gmaps_scraper.core.grid import GeoPoint, bbox_from_center, parse_coordinate
from gmaps_scraper.zone import describe_zone, normalize_categories, run_params


class ZoneIn(BaseModel):
    """Zona de búsqueda: un texto ("Palermo, Buenos Aires"), una coordenada + radio, o un rectángulo."""

    mode: Literal["text", "coord", "bbox"]
    location: Optional[str] = None
    coord: Optional[str] = Field(
        None, description="Coordenada pegada desde Google Maps: '-31.42, -64.18', un link de Maps o grados/min/seg."
    )
    shape: Literal["circle", "square"] = Field(
        "circle", description="Con una coordenada: círculo (usa radius_km) o cuadrado (usa side_km)."
    )
    radius_km: float = Field(0, ge=0, le=50, description="0 = una sola búsqueda, sin barrido en grilla.")
    side_km: Optional[float] = Field(None, gt=0, le=100, description="Lado del cuadrado, centrado en la coordenada.")
    bbox: Optional[tuple[float, float, float, float]] = Field(
        None, description="min_lat, max_lat, min_lon, max_lon"
    )

    @model_validator(mode="after")
    def _check_mode(self) -> "ZoneIn":
        if self.mode == "text":
            if not (self.location or "").strip():
                raise ValueError("Indicá la zona (por ejemplo, 'Palermo, Buenos Aires').")
            self.location = self.location.strip()
        elif self.mode == "coord":
            if not (self.coord or "").strip():
                raise ValueError("Indicá la coordenada central.")
            parse_coordinate(self.coord)  # ValueError con mensaje claro si no se reconoce
            if self.shape == "square" and not self.side_km:
                raise ValueError("Indicá el lado del cuadrado (side_km).")
        else:
            if self.bbox is None:
                raise ValueError("Indicá el rectángulo (min_lat, max_lat, min_lon, max_lon).")
            lat0, lat1, lon0, lon1 = self.bbox
            if lat0 >= lat1 or lon0 >= lon1:
                raise ValueError("En el rectángulo, los mínimos deben ser menores que los máximos.")
            if not (-90 <= lat0 and lat1 <= 90 and -180 <= lon0 and lon1 <= 180):
                raise ValueError("Coordenadas del rectángulo fuera de rango.")
        return self

    @property
    def center(self) -> Optional[GeoPoint]:
        return parse_coordinate(self.coord) if self.mode == "coord" and self.coord else None

    @property
    def is_square(self) -> bool:
        return self.mode == "coord" and self.shape == "square"

    @property
    def effective_bbox(self) -> Optional[tuple[float, float, float, float]]:
        """El rectángulo a buscar: el indicado, o el cuadrado calculado alrededor de la coordenada."""
        if self.is_square and self.center and self.side_km:
            return bbox_from_center(self.center.lat, self.center.lon, self.side_km)
        return self.bbox if self.mode == "bbox" else None


class SearchIn(BaseModel):
    categories: list[str] = Field(
        default_factory=list, description="Vacío = se recorre la lista de rubros comunes (DEFAULT_CATEGORIES)."
    )
    zone: ZoneIn
    limit: int = Field(50, ge=0, le=5000, description="Máximo de resultados de la búsqueda. 0 = sin límite.")
    min_reviews: int = Field(0, ge=0, le=1_000_000, description="Solo negocios con al menos estas reseñas en Google.")
    max_reviews: Optional[int] = Field(None, ge=1, le=1_000_000, description="Solo negocios con hasta estas reseñas. Vacío = sin tope.")
    min_rating: Optional[float] = Field(None, ge=1, le=5, description="Solo negocios con al menos estas estrellas (ej. 3.5).")
    max_rating: Optional[float] = Field(None, ge=1, le=5, description="Solo negocios con hasta estas estrellas (ej. 4.5).")
    step_km: float = Field(GRID_STEP_KM, ge=0.3, le=5, description="Separación entre puntos de la grilla.")
    zoom: int = Field(DEFAULT_ZOOM, ge=12, le=18)
    with_reputation: bool = Field(
        True, description="Leer de cada negocio el histograma de estrellas, los temas y las reseñas visibles."
    )
    show_browser: bool = False
    verbose: bool = False

    @model_validator(mode="after")
    def _check_reviews(self) -> "SearchIn":
        if self.max_reviews is not None and self.max_reviews < self.min_reviews:
            raise ValueError("El máximo de reseñas no puede ser menor que el mínimo.")
        if self.min_rating is not None and self.max_rating is not None and self.max_rating < self.min_rating:
            raise ValueError("El máximo de estrellas no puede ser menor que el mínimo.")
        return self

    def resolved_categories(self) -> list[str]:
        return normalize_categories(self.categories)

    def _bbox_text(self) -> Optional[str]:
        box = self.zone.effective_bbox
        return ",".join(str(v) for v in box) if box else None

    def zone_label(self) -> str:
        c = self.zone.center
        if self.zone.is_square and c:
            return f"Cuadrado de {self.zone.side_km:g} km alrededor de {c.lat:.6f}, {c.lon:.6f}"
        return describe_zone(
            self.zone.location, c.lat if c else None, c.lon if c else None, self.zone.radius_km, self._bbox_text()
        )

    def params(self) -> dict:
        c = self.zone.center
        params = run_params(
            limit=self.limit, radius_km=0.0 if self.zone.is_square else self.zone.radius_km, step_km=self.step_km,
            zoom=self.zoom, location=self.zone.location, lat=c.lat if c else None, lon=c.lon if c else None,
            bbox=self._bbox_text(), min_reviews=self.min_reviews, max_reviews=self.max_reviews,
            min_rating=self.min_rating, max_rating=self.max_rating,
        )
        params.update(shape=self.zone.shape if self.zone.mode == "coord" else None, side_km=self.zone.side_km)
        return params

    def to_cli_args(self) -> list[str]:
        """Argumentos de `gmaps_scraper.main scrape` equivalentes a esta búsqueda."""
        args: list[str] = []
        for cat in self.resolved_categories():
            args += ["--category", cat]
        radius = 0.0 if self.zone.is_square else self.zone.radius_km
        args += ["--limit", str(self.limit), "--step-km", str(self.step_km), "--zoom", str(self.zoom),
                 "--radius-km", str(radius)]
        c = self.zone.center
        if self.zone.mode == "text":
            args += ["--location", self.zone.location or ""]
        elif self.zone.is_square:  # cuadrado: rectángulo + centro (para medir distancias)
            args += ["--bbox", self._bbox_text() or "", "--lat", repr(c.lat), "--lon", repr(c.lon)]
        elif c is not None:
            args += ["--lat", repr(c.lat), "--lon", repr(c.lon)]
        else:
            args += ["--bbox", self._bbox_text() or ""]
        if self.min_reviews:
            args += ["--min-reviews", str(self.min_reviews)]
        if self.max_reviews:
            args += ["--max-reviews", str(self.max_reviews)]
        if self.min_rating:
            args += ["--min-rating", f"{self.min_rating:g}"]
        if self.max_rating:
            args += ["--max-rating", f"{self.max_rating:g}"]
        if not self.with_reputation:
            args.append("--no-reputation")
        if self.show_browser:
            args.append("--show-browser")
        if self.verbose:
            args.append("--verbose")
        return args


class ZonePreviewIn(BaseModel):
    zone: ZoneIn
    step_km: float = Field(GRID_STEP_KM, ge=0.3, le=5)
    categories: list[str] = Field(default_factory=list, description="Vacío = la lista de rubros comunes.")


class SearchLabelIn(BaseModel):
    label: Optional[str] = Field(None, max_length=120, description="Vacío = quitar el nombre y volver a mostrar la zona.")


class SearchOut(BaseModel):
    id: int
    status: Literal["running", "done", "stopped", "error"]
    started_at: str
    finished_at: Optional[str] = None
    categories: list[str]
    zone: str
    label: Optional[str] = Field(None, description="Nombre puesto a mano. Vacío = se muestra la zona.")
    params: dict
    results_count: int = 0
    no_web_count: int = Field(0, description="Resultados sin sitio propio: sin web, solo redes o agregador.")


class TopicOut(BaseModel):
    topic: str
    count: int


class SampleReviewOut(BaseModel):
    stars: Optional[int] = None
    date: Optional[str] = None
    text: Optional[str] = None
    owner_replied: bool = False


class ReputationOut(BaseModel):
    """Lo que un visitante anónimo ve de las reseñas de un negocio (ver gmaps_scraper.core.reputation)."""

    stars: dict[str, int] = Field(description="Cantidad de reseñas por estrella, claves '1' a '5'.")
    total: int
    negative_ratio: Optional[float] = Field(None, description="Proporción de reseñas de 1 y 2 estrellas.")
    positive_ratio: Optional[float] = Field(None, description="Proporción de reseñas de 4 y 5 estrellas.")
    topics: list[TopicOut] = []
    reviews: list[SampleReviewOut] = []


class ScoreReasonOut(BaseModel):
    text: str
    effect: Literal["+", "-", "?"] = Field(..., description="+ suma, - resta, ? sin dato (no cuenta)")


class ProspectScoreOut(BaseModel):
    """Necesidad digital y propensión a comprar (0-100), cada una con su confianza (qué parte de las señales
    se conoce) y su "por qué". Prioridad = media geométrica de las dos."""
    priority: Optional[int] = None
    quadrant: Optional[Literal["ideal", "educar", "mejora", "descartar"]] = None
    need: Optional[int] = None
    need_confidence: float = 0
    need_reasons: list[ScoreReasonOut] = []
    propensity: Optional[int] = None
    propensity_confidence: float = 0
    propensity_reasons: list[ScoreReasonOut] = []


class FollowUpOut(BaseModel):
    """Aviso de seguimiento: `due` = llegó la fecha de volver a contactar; `stale` = más de 48 h sin novedades."""
    kind: Literal["due", "stale"]
    date: Optional[str] = Field(None, description="due: el día agendado (AAAA-MM-DD).")
    days_late: Optional[int] = Field(None, description="due: días desde la fecha agendada (0 = hoy).")
    since: Optional[str] = Field(None, description="stale: la última novedad (nota o cambio de columna).")
    hours: Optional[int] = Field(None, description="stale: horas desde la última novedad.")


class FollowUpItemOut(BaseModel):
    id: str
    name: str
    status: str
    priority: Optional[str] = None
    list_id: Optional[int] = None
    list_name: Optional[str] = None
    follow_up: FollowUpOut


class FollowUpsOut(BaseModel):
    count: int
    due: int
    stale: int
    items: list[FollowUpItemOut]


class LeadOut(BaseModel):
    id: str
    name: str
    query_category: str
    detected_category: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    raw_website: Optional[str] = None
    website_type: str
    rating: Optional[float] = None
    reviews_count: int = 0
    price_level: Optional[str] = None
    is_claimed: bool = False
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    maps_url: Optional[str] = None
    lead_score: int = 0
    scraped_at: str
    maps_profile: Optional[dict[str, bool]] = Field(None, description="Perfil de Maps: horarios, Acerca de, reserva, pedido, menú.")
    instagram: Optional[Literal["activo", "poco_activo", "no_tiene"]] = Field(None, description="Revisado a mano.")
    prospect_score: Optional[ProspectScoreOut] = None
    distance_km: Optional[float] = None
    saved: Optional[bool] = Field(None, description="Solo en resultados: ya está en Mis prospectos.")
    saved_list_id: Optional[int] = Field(None, description="Solo en resultados: en qué lista de Mis prospectos está.")
    list_id: Optional[int] = Field(None, description="Solo en Mis prospectos: su lista.")
    list_name: Optional[str] = None
    reputation: Optional[ReputationOut] = None
    status: Optional[str] = Field(None, description="Solo en Mis prospectos: clave de la columna del tablero.")
    status_label: Optional[str] = Field(None, description="Solo en Mis prospectos: nombre de esa columna en su lista.")
    status_updated_at: Optional[str] = Field(None, description="Desde cuándo está en esa columna.")
    note: Optional[str] = Field(None, description="La última nota.")
    note_at: Optional[str] = Field(None, description="Cuándo se escribió (o editó) la última nota.")
    notes_count: Optional[int] = None
    notes_text: Optional[str] = Field(None, description="Solo en Mis prospectos: el texto de todas las notas, para buscar.")
    contacts: Optional[list["ContactOut"]] = Field(None, description="Solo en Mis prospectos: mails, teléfonos y redes además del de Maps.")
    priority: Optional[Literal["alta", "media", "baja"]] = Field(None, description="Solo en Mis prospectos: asignada a mano.")
    tags: Optional[list[str]] = Field(None, description="Solo en Mis prospectos.")
    next_contact: Optional[str] = Field(None, description="Solo en Mis prospectos: cuándo volver a contactarlo (AAAA-MM-DD).")
    follow_up: Optional[FollowUpOut] = Field(None, description="Solo en Mis prospectos: si pide seguimiento hoy.")


ContactKind = Literal["email", "phone", "whatsapp", "instagram", "facebook", "web", "other"]


class ContactOut(BaseModel):
    id: int
    kind: ContactKind
    value: str
    label: Optional[str] = None
    source: str = "manual"
    created_at: str


class ContactIn(BaseModel):
    kind: ContactKind
    value: str = Field(..., max_length=200)
    label: Optional[str] = Field(None, max_length=40, description="Por ejemplo: 'el dueño', 'administración'.")


class ContactParseIn(BaseModel):
    text: str = Field(..., max_length=20000, description="Texto copiado de la página del negocio (Facebook, un directorio…).")


class ContactParsedOut(ContactIn):
    exists: bool = Field(False, description="Ya está cargado en el prospecto.")


class ContactsImportIn(BaseModel):
    items: list[ContactIn] = Field(min_length=1, max_length=30)
    source: Literal["pegado", "web"] = Field("pegado", description="De dónde salieron: texto pegado o su sitio web.")


class WebContactsIn(BaseModel):
    url: Optional[str] = Field(None, max_length=500, description="Vacío = su web de Maps o la que tenga cargada.")


class WebContactsOut(BaseModel):
    url: str = Field(..., description="La página que se leyó (después de redirecciones).")
    pages: int = Field(..., description="Cuántas páginas del sitio se leyeron.")
    contacts: list[ContactParsedOut]


class ContactsImportOut(BaseModel):
    added: int
    skipped: int
    contacts: list[ContactOut]


class ImportPlaceIn(BaseModel):
    url: str = Field(..., min_length=10, description="Link de la ficha de Maps (el que copia 'Compartir').")
    list_id: Optional[int] = Field(None, description="Lista de Mis prospectos. Vacío = la primera.")
    move_existing: bool = Field(False, description="Si ya estaba en otra lista, mudarlo a esta.")

    @field_validator("url")
    @classmethod
    def _looks_like_a_link(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith("http"):
            raise ValueError("Pegá el link completo de la ficha de Maps (empieza con https://).")
        return v


class ProspectUpdateIn(BaseModel):
    status: Optional[str] = Field(None, max_length=40, description="Clave de una columna de la lista del prospecto.")
    note: Optional[str] = Field(None, max_length=4000, description="Si viene con texto, se suma al historial de notas.")
    instagram: Optional[Literal["activo", "poco_activo", "no_tiene", ""]] = Field(
        None, description="Lo que se vio en su Instagram. Vacío = sin revisar; sin el campo, no cambia.")
    priority: Optional[Literal["alta", "media", "baja", ""]] = Field(None, description="Vacío = sin prioridad; sin el campo, no cambia.")
    tags: Optional[list[str]] = Field(None, max_length=8, description="Reemplaza los tags. Sin el campo, no cambian.")
    next_contact: Optional[str] = Field(
        None, pattern=r"^(\d{4}-\d{2}-\d{2})?$", description="Cuándo volver a contactarlo (AAAA-MM-DD). Vacío = sin fecha.")


class NoteIn(BaseModel):
    text: str = Field(..., max_length=4000)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("La nota está vacía")
        return v.strip()


class NoteOut(BaseModel):
    id: int
    text: str
    created_at: str
    updated_at: Optional[str] = None


class ProspectEventOut(BaseModel):
    status: str
    detail: Optional[str] = None
    at: str


class IdsIn(BaseModel):
    ids: list[str] = Field(min_length=1)


class SaveIn(IdsIn):
    list_id: Optional[int] = Field(None, description="Lista de Mis prospectos. Vacío = la primera.")
    move_existing: bool = Field(False, description="Los que ya estaban en otra lista, mudarlos a esta.")


class ElsewhereOut(BaseModel):
    id: str
    name: str
    list_id: Optional[int] = None
    list_name: Optional[str] = None


class SavedOut(BaseModel):
    saved: int
    list_id: Optional[int] = None
    new: int = 0
    moved: int = 0
    elsewhere: list[ElsewhereOut] = Field(default_factory=list, description="Ya estaban en otra lista y no se mudaron.")


class StageOut(BaseModel):
    id: Optional[int] = None
    key: str = Field(..., description="Lo que se guarda como estado del prospecto. No cambia aunque se renombre.")
    label: str
    color: str
    help: Optional[str] = None
    position: int = 0
    open: bool = Field(True, description="Abierta: sus prospectos piden seguimiento. Cerrada: ya hay una decisión.")
    entry: bool = Field(False, description="La de entrada: ahí caen los nuevos. Una por lista, no se borra.")
    count: int = 0


TemplateChannel = Literal["whatsapp", "email", "both"]


class TemplateOut(BaseModel):
    id: int
    list_id: int
    name: str
    channel: TemplateChannel
    subject: Optional[str] = None
    body: str
    position: int = 0
    created_at: str
    updated_at: Optional[str] = None


class TemplateIn(BaseModel):
    name: str = Field(..., max_length=60)
    channel: TemplateChannel = "whatsapp"
    subject: Optional[str] = Field(None, max_length=150, description="Asunto, si va por mail.")
    body: str = Field(..., max_length=4000, description="Puede llevar {nombre}, {rubro}, {direccion}, {rating}, {reseñas}, {propuesta}, {mi_nombre}, {mi_empresa}.")


class TemplateUpdateIn(BaseModel):
    name: Optional[str] = Field(None, max_length=60)
    channel: Optional[TemplateChannel] = None
    subject: Optional[str] = Field(None, max_length=150, description="Vacío = sin asunto.")
    body: Optional[str] = Field(None, max_length=4000)


class TemplateOrderIn(BaseModel):
    ids: list[int] = Field(min_length=1)


class TemplateCopyIn(BaseModel):
    from_list_id: int
    ids: Optional[list[int]] = Field(None, description="Cuáles copiar. Vacío = todos.")


class ProspectListOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    position: int = 0
    created_at: str
    count: int = 0
    stages: list[StageOut] = Field(default_factory=list, description="Las columnas de su tablero, en orden.")
    templates: list[TemplateOut] = Field(default_factory=list, description="Sus mensajes guardados, en orden.")


class TemplatesCopiedOut(BaseModel):
    copied: int
    skipped: int
    list: ProspectListOut


class ProspectListIn(BaseModel):
    name: str = Field(..., max_length=60)
    description: Optional[str] = Field(None, max_length=1000)


class ProspectListUpdateIn(BaseModel):
    name: Optional[str] = Field(None, max_length=60)
    description: Optional[str] = Field(None, max_length=1000, description="Vacío = sin descripción.")


class MoveIn(IdsIn):
    list_id: int


_COLOR = r"^#[0-9a-fA-F]{6}$"


class StageIn(BaseModel):
    label: str = Field(..., max_length=30)
    color: Optional[str] = Field(None, pattern=_COLOR, description="Vacío = el primero libre de la paleta.")
    open: bool = True


class StageUpdateIn(BaseModel):
    label: Optional[str] = Field(None, max_length=30)
    color: Optional[str] = Field(None, pattern=_COLOR)
    open: Optional[bool] = None


class StageOrderIn(BaseModel):
    ids: list[int] = Field(min_length=1, description="Todas las columnas de la lista, en el orden nuevo.")


class StageDeletedOut(BaseModel):
    moved: int


class ListDeletedOut(BaseModel):
    moved: int
    deleted: int


class RemovedOut(BaseModel):
    removed: int


class StatsOut(BaseModel):
    total: int
    avg_score: float
    by_type: dict[str, int]
    by_category: dict[str, int]


class LogFileOut(BaseModel):
    name: str
    size: int
    modified: str


class LogTailOut(BaseModel):
    name: str
    total: int
    lines: list[str]
