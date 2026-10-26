"""Capa SQLite: historial de búsquedas, sus resultados y los prospectos guardados.

- `search_runs` / `run_results`: lo que devolvió cada búsqueda. Es el historial de trabajo:
  no son prospectos hasta que el usuario elige guardarlos.
- `leads`: "Mis prospectos", solo lo que el usuario seleccionó para trabajar.
- `prospect_status` / `prospect_events`: el seguimiento de cada prospecto (estado del tablero e historial
  de cambios).
- `prospect_notes`: las notas de cada prospecto, una por vez que se anota algo, con su fecha (se pueden editar).
- `prospect_meta`: lo que se le asigna a mano a cada prospecto: prioridad, tags y cuándo volver a contactarlo.
- `prospect_lists`: las listas (solapas) de Mis prospectos. Cada prospecto está en una sola (`leads.list_id`);
  al pasar a listas, los que ya existían quedaron en "General" (antes se hace una copia de la base).
- `prospect_contacts`: los contactos de cada prospecto (mails, teléfonos, WhatsApp, redes), cargados a mano o
  leídos de un texto pegado.
- `list_templates`: los mensajes guardados de cada lista (para WhatsApp o mail), con datos del prospecto que se
  completan al usarlos.
- `prospect_stages`: las columnas del tablero de cada lista (nombre, color, orden, abierta o cerrada). El estado
  de un prospecto es la clave de una columna de su lista; las listas que ya existían recibieron las seis de
  siempre, con las mismas claves (antes se hace una copia de la base).
"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Callable, Iterable, Optional, Union

from gmaps_scraper.models import LeadRecord, Reputation, SampleReview, WebsiteType
from gmaps_scraper.pipeline.contacts import clean_contact, clean_label
from gmaps_scraper.pipeline.follow_up import OPEN_STATUSES, PRIORITIES, clean_date, clean_tags, follow_up
from gmaps_scraper.pipeline.prospect_score import INSTAGRAM_STATES, score_prospect

# Quejas leídas por negocio (del análisis profundo): {id: {"analyzed", "solvable", "info", "replied"}}.
PainsProvider = Callable[[list[str]], dict[str, dict]]

COLUMNS = (
    "id", "name", "query_category", "detected_category", "address", "phone",
    "raw_website", "website_type", "rating", "reviews_count", "price_level",
    "is_claimed", "latitude", "longitude", "maps_url", "lead_score", "scraped_at", "maps_profile",
)
# Columnas que se agregaron después: las bases viejas se actualizan solas al abrirse.
_ADDED_COLUMNS = {"maps_profile": "TEXT"}
_ADDED_RUN_COLUMNS = {"label": "TEXT"}  # nombre que el usuario le puso a la búsqueda (vacío = se muestra la zona)

_LEAD_COLUMNS_SQL = """
    name              TEXT NOT NULL,
    query_category    TEXT NOT NULL,
    detected_category TEXT,
    address           TEXT,
    phone             TEXT,
    raw_website       TEXT,
    website_type      TEXT NOT NULL,
    rating            REAL,
    reviews_count     INTEGER NOT NULL DEFAULT 0,
    price_level       TEXT,
    is_claimed        INTEGER NOT NULL DEFAULT 0,
    latitude          REAL,
    longitude         REAL,
    maps_url          TEXT,
    lead_score        INTEGER NOT NULL DEFAULT 0,
    scraped_at        TEXT NOT NULL,
    maps_profile      TEXT                    -- JSON: perfil de Maps (horarios, "Acerca de", reserva, pedido, menú)
"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS leads (
    id                TEXT PRIMARY KEY,
    {_LEAD_COLUMNS_SQL}
);
CREATE INDEX IF NOT EXISTS idx_leads_website_type ON leads (website_type);
CREATE INDEX IF NOT EXISTS idx_leads_lead_score ON leads (lead_score);
CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads (phone);

CREATE TABLE IF NOT EXISTS search_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running',  -- running | done | error | stopped
    categories    TEXT NOT NULL,                     -- JSON list
    zone          TEXT NOT NULL,                     -- descripción legible de la zona
    params        TEXT NOT NULL DEFAULT '{{}}',      -- JSON con los parámetros de la corrida
    label         TEXT                               -- nombre puesto a mano (vacío = se muestra la zona)
);

CREATE TABLE IF NOT EXISTS run_results (
    run_id            INTEGER NOT NULL,
    id                TEXT NOT NULL,
    {_LEAD_COLUMNS_SQL},
    distance_km       REAL,
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_run_results_run ON run_results (run_id);

-- Reputación por negocio (mismo id que el lead): histograma, temas y reseñas visibles sin sesión.
-- Va aparte para que sirva tanto a los resultados de una búsqueda como a Mis prospectos.
-- Seguimiento de Mis prospectos. Un prospecto sin fila acá está "pendiente".
CREATE TABLE IF NOT EXISTS prospect_status (
    id         TEXT PRIMARY KEY,              -- mismo id que leads
    status     TEXT NOT NULL,
    note       TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prospect_events (
    seq    INTEGER PRIMARY KEY AUTOINCREMENT,
    id     TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prospect_events_id ON prospect_events (id);
CREATE TABLE IF NOT EXISTS prospect_notes (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    id         TEXT NOT NULL,                 -- mismo id que leads
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT                           -- si se editó
);
CREATE INDEX IF NOT EXISTS idx_prospect_notes_id ON prospect_notes (id);

-- Listas (solapas) de Mis prospectos. Cada prospecto está en una sola: leads.list_id.
CREATE TABLE IF NOT EXISTS prospect_lists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    description TEXT,
    position    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

-- Columnas del tablero, propias de cada lista. `key` es lo que se guarda en prospect_status.status y no cambia
-- nunca (renombrar cambia solo `label`). Una por lista es la de entrada (`entry`): ahí están los prospectos sin
-- estado guardado (los nuevos) y no se borra. Las abiertas (`open`) piden seguimiento; las cerradas ya tienen una
-- decisión.
CREATE TABLE IF NOT EXISTS prospect_stages (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id  INTEGER NOT NULL,
    key      TEXT NOT NULL,
    label    TEXT NOT NULL,
    color    TEXT NOT NULL,
    help     TEXT,                            -- para qué es (las de siempre); se borra si se la renombra
    position INTEGER NOT NULL DEFAULT 0,
    open     INTEGER NOT NULL DEFAULT 1,
    entry    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (list_id, key)
);

-- Contactos de cada prospecto además de su teléfono de Maps. `key` es la forma normalizada del dato: el mismo mail,
-- número o usuario escrito de otra manera no se carga dos veces.
CREATE TABLE IF NOT EXISTS prospect_contacts (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    id         TEXT NOT NULL,                 -- mismo id que leads
    kind       TEXT NOT NULL,                 -- email | phone | whatsapp | instagram | facebook | web | other
    value      TEXT NOT NULL,
    key        TEXT NOT NULL,
    label      TEXT,                          -- "el dueño", "administración"
    source     TEXT NOT NULL DEFAULT 'manual',  -- manual | pegado
    created_at TEXT NOT NULL,
    UNIQUE (id, key)
);
CREATE INDEX IF NOT EXISTS idx_prospect_contacts_id ON prospect_contacts (id);

-- Mensajes guardados de cada lista: plantillas para WhatsApp o mail. El texto puede llevar {{nombre}}, {{rubro}}, etc.,
-- que se completan con los datos del prospecto al usarlo (eso lo hace la interfaz).
CREATE TABLE IF NOT EXISTS list_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id    INTEGER NOT NULL,
    name       TEXT NOT NULL,
    channel    TEXT NOT NULL DEFAULT 'whatsapp',  -- whatsapp | email | both
    subject    TEXT,                               -- asunto, si va por mail
    body       TEXT NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_list_templates_list ON list_templates (list_id);

-- Lo que se le asigna a mano a cada prospecto (mismo id que leads).
CREATE TABLE IF NOT EXISTS prospect_meta (
    id           TEXT PRIMARY KEY,
    priority     TEXT,                        -- alta | media | baja (NULL = sin asignar)
    tags         TEXT NOT NULL DEFAULT '[]',  -- JSON: lista de tags
    next_contact TEXT,                        -- AAAA-MM-DD: cuándo volver a contactarlo
    updated_at   TEXT NOT NULL
);

-- Señales que se cargan a mano (lo que no se puede leer solo), por negocio: hoy, si su Instagram está activo.
CREATE TABLE IF NOT EXISTS manual_signals (
    id         TEXT PRIMARY KEY,
    instagram  TEXT,                          -- activo | poco_activo | no_tiene (NULL = sin revisar)
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reputation (
    id         TEXT PRIMARY KEY,
    stars      TEXT NOT NULL,                 -- JSON: cantidad de reseñas por estrella (1 a 5)
    topics     TEXT NOT NULL DEFAULT '[]',    -- JSON: lista de pares tema / cantidad
    reviews    TEXT NOT NULL DEFAULT '[]',    -- JSON: reseñas de muestra (estrellas, fecha, texto, respuesta del dueño)
    updated_at TEXT NOT NULL
);
"""

NO_WEBSITE_TYPES = (WebsiteType.NONE, WebsiteType.SOCIAL_MEDIA, WebsiteType.AGGREGATOR)
# Columnas con las que arranca cada lista, en orden (la primera es la de entrada): clave, nombre, color, para qué es.
DEFAULT_STAGES = (
    ("pendiente", "Pendiente", "#93a1b8", "Guardado, todavía sin contactar"),
    ("contactado", "Contactado", "#6b9cff", "Ya hubo un primer contacto"),
    ("propuesta", "Propuesta enviada", "#f5c04a", "Tiene una propuesta o presupuesto"),
    ("cerrado", "Cerrado", "#22c7be", "Aceptó: es cliente"),
    ("rechazado", "Rechazado", "#f26b6b", "No le interesó"),
    ("freezado", "Freezado", "#9ad7ff", "En pausa: retomar más adelante"),
)
PROSPECT_STATUSES = tuple(s[0] for s in DEFAULT_STAGES)
_DEFAULT_LABELS = {key: label for key, label, *_ in DEFAULT_STAGES}
# Colores que van tomando las columnas nuevas (el primero que la lista no use).
STAGE_COLORS = ("#b48cff", "#ff9f5a", "#6fd38b", "#ff7fc0", "#e6d36a", "#5fc8e8",
                "#93a1b8", "#6b9cff", "#f5c04a", "#22c7be", "#f26b6b", "#9ad7ff")
MAX_STAGES = 12
MAX_LIST_DESCRIPTION = 1000
TEMPLATE_CHANNELS = ("whatsapp", "email", "both")
MAX_TEMPLATES = 20
MAX_TEMPLATE_BODY = 4000
MAX_STAGE_LABEL = 30
# Resultados de una búsqueda sin sitio propio (sin web, solo redes o agregador): lo que se prospecta.
_NO_WEB_COUNT = ("COALESCE(SUM(CASE WHEN rr.website_type IN ("
                 + ", ".join(f"'{t.value}'" for t in NO_WEBSITE_TYPES) + ") THEN 1 ELSE 0 END), 0) AS no_web_count")


def _default_stages(list_id: Optional[int]) -> list[dict]:
    """Las columnas de siempre, como si estuvieran guardadas (para una lista que todavía no tiene las suyas)."""
    return [{"id": None, "list_id": list_id, "key": key, "label": label, "color": color, "help": help_,
             "position": i, "open": key in OPEN_STATUSES, "entry": i == 0}
            for i, (key, label, color, help_) in enumerate(DEFAULT_STAGES)]


def _entry_stage(stages: list[dict]) -> dict:
    """La columna de entrada: donde están los prospectos sin estado guardado."""
    return next((s for s in stages if s["entry"]), stages[0])


def _stage_key(label: str, taken: set[str]) -> str:
    """Clave para una columna nueva: su nombre sin tildes ni símbolos, sin repetir otra de la misma lista."""
    base = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")[:24] or "columna"
    key, n = base, 2
    while key in taken:
        key, n = f"{base}_{n}", n + 1
    return key


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _lead_row(lead: LeadRecord) -> dict:
    data = lead.model_dump()
    data["website_type"] = lead.website_type.value
    data["is_claimed"] = int(lead.is_claimed)
    data["scraped_at"] = lead.scraped_at.isoformat()
    data["maps_profile"] = json.dumps(lead.maps_profile) if lead.maps_profile is not None else None
    return {c: data[c] for c in COLUMNS}


def _reputation_from_row(row: sqlite3.Row) -> Reputation:
    return Reputation(
        stars={int(k): v for k, v in json.loads(row["stars"]).items()},
        topics=[(t, c) for t, c in json.loads(row["topics"])],
        reviews=[SampleReview(**r) for r in json.loads(row["reviews"])],
    )


def _clean_rows(rows: Iterable[sqlite3.Row]) -> list[dict]:
    out = [dict(r) for r in rows]
    for r in out:
        r["is_claimed"] = bool(r["is_claimed"])
        if isinstance(r.get("maps_profile"), str):
            try:
                r["maps_profile"] = json.loads(r["maps_profile"])
            except ValueError:
                r["maps_profile"] = None
    return out


class LeadDatabase:
    def __init__(self, path: Path | str, pains: Optional[PainsProvider] = None,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        self.path = Path(path)
        self.pains = pains  # sin esto, el puntaje se calcula sin las quejas leídas (menos confianza)
        self.clock = clock or (lambda: datetime.now(timezone.utc))  # para los avisos de seguimiento
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), timeout=15)
        self.conn.row_factory = sqlite3.Row
        self._backup_before_migrations()
        self.conn.executescript(SCHEMA)
        self._add_missing_columns()
        self._migrate_notes()
        self._migrate_lists()
        self._migrate_stages()

    def _backup_before_migrations(self) -> Optional[Path]:
        """La primera vez que una base con prospectos se abre con un cambio de estructura, antes de tocarla se
        guarda una copia entera al lado: leads_backup_<fecha>_antes_de_listas.db (o _antes_de_columnas.db, si ya
        tenía listas). Una sola copia aunque falten los dos cambios."""
        if str(self.path) == ":memory:":
            return None
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(leads)")}
        if not have or self.conn.execute("SELECT 1 FROM leads LIMIT 1").fetchone() is None:
            return None
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "list_id" not in have:
            change = "listas"
        elif "prospect_stages" not in tables:
            change = "columnas"
        else:
            return None
        target = self.path.with_name(f"{self.path.stem}_backup_{datetime.now():%Y%m%d_%H%M%S}_antes_de_{change}.db")
        copy = sqlite3.connect(str(target))
        try:
            self.conn.backup(copy)
        finally:
            copy.close()
        return target

    def _migrate_lists(self) -> None:
        """Agrega leads.list_id y deja todos los prospectos en una lista. Se puede correr las veces que sea."""
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(leads)")}
        had_leads = self.conn.execute("SELECT 1 FROM leads LIMIT 1").fetchone() is not None
        if "list_id" not in have:
            try:
                self.conn.execute("ALTER TABLE leads ADD COLUMN list_id INTEGER")
            except sqlite3.OperationalError as exc:  # otro proceso la agregó en el medio
                if "duplicate column" not in str(exc).lower():
                    raise
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_list ON leads (list_id)")
        self.conn.execute(
            """INSERT INTO prospect_lists (name, description, position, created_at)
               SELECT 'General', ?, 0, ? WHERE NOT EXISTS (SELECT 1 FROM prospect_lists)""",
            ("Los prospectos que ya tenías antes de las listas." if had_leads else None, _now()))
        self.conn.execute(
            "UPDATE leads SET list_id = ? WHERE list_id IS NULL OR list_id NOT IN (SELECT id FROM prospect_lists)",
            (self.default_list_id(),))
        self.conn.commit()

    def _migrate_stages(self) -> None:
        """Cada lista sin columnas recibe las de siempre, con las mismas claves: nadie cambia de columna.
        Se puede correr las veces que sea."""
        missing = [r[0] for r in self.conn.execute(
            "SELECT id FROM prospect_lists WHERE id NOT IN (SELECT list_id FROM prospect_stages)")]
        if missing:
            with self.conn:
                for list_id in missing:
                    self._seed_stages(list_id)

    def _seed_stages(self, list_id: int) -> None:
        self.conn.executemany(
            """INSERT OR IGNORE INTO prospect_stages (list_id, key, label, color, help, position, open, entry)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [(list_id, s["key"], s["label"], s["color"], s["help"], s["position"], int(s["open"]), int(s["entry"]))
             for s in _default_stages(list_id)])

    def _add_missing_columns(self) -> None:
        for table in ("leads", "run_results"):
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for column, kind in _ADDED_COLUMNS.items():
                if column not in have:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(search_runs)")}
        for column, kind in _ADDED_RUN_COLUMNS.items():
            if column not in have:
                self.conn.execute(f"ALTER TABLE search_runs ADD COLUMN {column} {kind}")
        self.conn.commit()

    def _migrate_notes(self) -> None:
        """Antes había una sola nota por prospecto (en prospect_status): pasa a ser la primera del historial."""
        if self.conn.execute("SELECT 1 FROM prospect_status WHERE note IS NOT NULL LIMIT 1").fetchone() is None:
            return
        with self.conn:
            self.conn.execute(
                """INSERT INTO prospect_notes (id, text, created_at)
                   SELECT id, TRIM(note), updated_at FROM prospect_status WHERE note IS NOT NULL AND TRIM(note) != ''""")
            self.conn.execute("UPDATE prospect_status SET note = NULL WHERE note IS NOT NULL")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "LeadDatabase":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ Mis prospectos

    def upsert(self, lead: LeadRecord, list_id: Optional[int] = None) -> None:
        self._upsert_rows([_lead_row(lead)], list_id)

    def _upsert_rows(self, rows: list[dict], list_id: Optional[int] = None) -> None:
        """Guarda o actualiza los datos. La lista se fija solo al entrar: uno que ya estaba no se muda."""
        target = list_id or self.default_list_id()
        placeholders = ", ".join(f":{c}" for c in COLUMNS)
        updates = ", ".join(f"{c} = excluded.{c}" for c in COLUMNS if c != "id")
        with self.conn:
            self.conn.executemany(
                f"INSERT INTO leads ({', '.join(COLUMNS)}, list_id) VALUES ({placeholders}, :_list_id) "
                f"ON CONFLICT(id) DO UPDATE SET {updates}",
                [{**r, "_list_id": target} for r in rows],
            )

    def delete_leads(self, ids: Iterable[str]) -> int:
        ids = [(i,) for i in ids]
        with self.conn:
            cur = self.conn.executemany("DELETE FROM leads WHERE id = ?", ids)
            self.conn.executemany("DELETE FROM prospect_status WHERE id = ?", ids)
            self.conn.executemany("DELETE FROM prospect_events WHERE id = ?", ids)
            self.conn.executemany("DELETE FROM prospect_notes WHERE id = ?", ids)
            self.conn.executemany("DELETE FROM prospect_meta WHERE id = ?", ids)
            self.conn.executemany("DELETE FROM prospect_contacts WHERE id = ?", ids)
        return cur.rowcount if cur.rowcount >= 0 else len(ids)

    def saved_ids(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT id FROM leads")}

    def iter_dedup_records(self) -> Iterable[dict]:
        cur = self.conn.execute(
            "SELECT id, name, address, phone, latitude, longitude, maps_url FROM leads"
        )
        for row in cur:
            yield dict(row)

    def query_leads(
        self,
        min_score: int = 0,
        no_website_only: bool = False,
        category: Optional[str] = None,
        limit: Optional[int] = None,
        list_id: Optional[int] = None,
    ) -> list[dict]:
        sql = "SELECT * FROM leads WHERE lead_score >= ?"
        params: list = [min_score]
        if list_id is not None:
            sql += " AND list_id = ?"
            params.append(list_id)
        if no_website_only:
            sql += f" AND website_type IN ({', '.join('?' for _ in NO_WEBSITE_TYPES)})"
            params.extend(t.value for t in NO_WEBSITE_TYPES)
        if category:
            sql += " AND query_category = ? COLLATE NOCASE"
            params.append(category)
        sql += " ORDER BY lead_score DESC, reviews_count DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return self._attach_status(self._enrich(_clean_rows(self.conn.execute(sql, params))))

    def get_prospect(self, lead_id: str) -> Optional[dict]:
        rows = _clean_rows(self.conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)))
        return self._attach_status(self._enrich(rows))[0] if rows else None

    # ------------------------------------------------------------------ Seguimiento de prospectos

    def _attach_status(self, rows: list[dict]) -> list[dict]:
        """Agrega `status`, `status_label` y `status_updated_at` (sin fila = la columna de entrada de su lista), la
        última nota con su fecha (`note`, `note_at`, `notes_count`) y el texto de todas (`notes_text`, para buscar), lo asignado a mano (`priority`, `tags`,
        `next_contact`) y el aviso de seguimiento (`follow_up`, solo en columnas abiertas) a cada prospecto."""
        ids = [r["id"] for r in rows]
        found: dict[str, sqlite3.Row] = {}
        notes: dict[str, sqlite3.Row] = {}
        meta: dict[str, sqlite3.Row] = {}
        all_notes: dict[str, list[str]] = {}
        contacts: dict[str, list[dict]] = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ", ".join("?" for _ in chunk)
            found.update({r["id"]: r for r in self.conn.execute(f"SELECT * FROM prospect_status WHERE id IN ({marks})", chunk)})
            meta.update({r["id"]: r for r in self.conn.execute(f"SELECT * FROM prospect_meta WHERE id IN ({marks})", chunk)})
            notes.update({r["id"]: r for r in self.conn.execute(
                f"""SELECT n.id, n.text, COALESCE(n.updated_at, n.created_at) AS at, c.total
                    FROM prospect_notes n JOIN (SELECT id, MAX(seq) AS last, COUNT(*) AS total FROM prospect_notes
                                                WHERE id IN ({marks}) GROUP BY id) c ON c.id = n.id AND c.last = n.seq""", chunk)})
            for r in self.conn.execute(f"SELECT id, text FROM prospect_notes WHERE id IN ({marks}) ORDER BY seq DESC", chunk):
                all_notes.setdefault(r["id"], []).append(r["text"])
            for r in self.conn.execute(f"SELECT * FROM prospect_contacts WHERE id IN ({marks}) ORDER BY seq", chunk):
                contacts.setdefault(r["id"], []).append(self._contact(r))
        stage_map = self._stage_map()
        for r in rows:
            st, note = found.get(r["id"]), notes.get(r["id"])
            r["status"] = st["status"] if st else _entry_stage(self._stages_of(r.get("list_id"), stage_map))["key"]
            r["status_updated_at"] = st["updated_at"] if st else None
            r["note"] = note["text"] if note else None
            r["note_at"] = note["at"] if note else None
            r["notes_count"] = note["total"] if note else 0
            r["notes_text"] = "\n".join(all_notes.get(r["id"], [])) or None
            r["contacts"] = contacts.get(r["id"], [])
            m = meta.get(r["id"])
            r["priority"] = m["priority"] if m else None
            r["tags"] = json.loads(m["tags"]) if m else []
            r["next_contact"] = m["next_contact"] if m else None
        now = self.clock()
        names = {r["id"]: r["name"] for r in self.conn.execute("SELECT id, name FROM prospect_lists")}
        for r in rows:
            stage = next((s for s in self._stages_of(r.get("list_id"), stage_map) if s["key"] == r["status"]), None)
            r["status_label"] = stage["label"] if stage else _DEFAULT_LABELS.get(r["status"], r["status"])
            r["follow_up"] = follow_up(r["status"], r["status_updated_at"], r["note_at"], r["next_contact"], now,
                                       is_open=stage["open"] if stage else None,
                                       is_entry=stage["entry"] if stage else None)
            if "list_id" in r:
                r["list_name"] = names.get(r["list_id"])
        return rows

    # ------------------------------------------------------------------ Contactos

    MAX_CONTACTS = 30

    @staticmethod
    def _contact(row: sqlite3.Row) -> dict:
        return {"id": row["seq"], "kind": row["kind"], "value": row["value"], "label": row["label"],
                "source": row["source"], "created_at": row["created_at"]}

    def _require_lead(self, lead_id: str) -> sqlite3.Row:
        lead = self.conn.execute("SELECT id, phone FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if lead is None:
            raise LookupError("Ese negocio no está en Mis prospectos")
        return lead

    def contacts(self, lead_id: str) -> list[dict]:
        self._require_lead(lead_id)
        return [self._contact(r) for r in self.conn.execute(
            "SELECT * FROM prospect_contacts WHERE id = ? ORDER BY seq", (lead_id,))]

    def add_contact(self, lead_id: str, kind: str, value: str, label: Optional[str] = None,
                    source: str = "manual") -> tuple[dict, str]:
        """Suma un contacto. Devuelve (contacto, "added" | "upgraded" | "exists"): si ya estaba, no se repite; un
        teléfono que ya estaba y ahora se sabe que tiene WhatsApp pasa a ser WhatsApp ("upgraded")."""
        self._require_lead(lead_id)
        clean, key = clean_contact(kind, value)
        label = clean_label(label)
        existing = self.conn.execute("SELECT * FROM prospect_contacts WHERE id = ? AND key = ?", (lead_id, key)).fetchone()
        with self.conn:
            if existing is not None:
                if kind == "whatsapp" and existing["kind"] == "phone":
                    self.conn.execute("UPDATE prospect_contacts SET kind = 'whatsapp', value = ?, label = COALESCE(?, label) "
                                      "WHERE seq = ?", (clean, label, existing["seq"]))
                    return self._contact(self.conn.execute("SELECT * FROM prospect_contacts WHERE seq = ?", (existing["seq"],)).fetchone()), "upgraded"
                return self._contact(existing), "exists"
            total = self.conn.execute("SELECT COUNT(*) FROM prospect_contacts WHERE id = ?", (lead_id,)).fetchone()[0]
            if total >= self.MAX_CONTACTS:
                raise ValueError(f"Hasta {self.MAX_CONTACTS} contactos por prospecto")
            cur = self.conn.execute(
                "INSERT INTO prospect_contacts (id, kind, value, key, label, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (lead_id, kind, clean, key, label, source, _now()))
        return self._contact(self.conn.execute("SELECT * FROM prospect_contacts WHERE seq = ?", (cur.lastrowid,)).fetchone()), "added"

    def add_contacts(self, lead_id: str, items: list[dict], source: str = "pegado") -> dict:
        """Suma varios (los que ya estaban se saltean). Devuelve cuántos se sumaron y cuántos ya estaban."""
        added = skipped = 0
        for item in items:
            try:
                _, status = self.add_contact(lead_id, item["kind"], item["value"], item.get("label"), source)
            except ValueError:
                skipped += 1
                continue
            if status == "exists":
                skipped += 1
            else:
                added += 1
        return {"added": added, "skipped": skipped}

    def delete_contact(self, lead_id: str, contact_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM prospect_contacts WHERE id = ? AND seq = ?", (lead_id, contact_id))
        return cur.rowcount > 0

    def known_contact_keys(self, lead_id: str) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT key FROM prospect_contacts WHERE id = ?", (lead_id,))}

    # ------------------------------------------------------------------ Prioridad, tags y recontacto

    _UNCHANGED = object()

    def set_meta(self, lead_id: str, priority=_UNCHANGED, tags=_UNCHANGED, next_contact=_UNCHANGED) -> bool:
        """Cambia lo que se pase (lo demás queda como estaba). Vacío o None borra ese dato.
        Devuelve False si el prospecto no existe."""
        if self.conn.execute("SELECT 1 FROM leads WHERE id = ?", (lead_id,)).fetchone() is None:
            return False
        row = self.conn.execute("SELECT * FROM prospect_meta WHERE id = ?", (lead_id,)).fetchone()
        data = {"priority": row["priority"] if row else None,
                "tags": json.loads(row["tags"]) if row else [],
                "next_contact": row["next_contact"] if row else None}
        if priority is not self._UNCHANGED:
            if priority and priority not in PRIORITIES:
                raise ValueError(f"Prioridad desconocida: '{priority}'")
            data["priority"] = priority or None
        if tags is not self._UNCHANGED:
            data["tags"] = clean_tags(tags or [])
        if next_contact is not self._UNCHANGED:
            data["next_contact"] = clean_date(next_contact)
        with self.conn:
            self.conn.execute(
                """INSERT INTO prospect_meta (id, priority, tags, next_contact, updated_at) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET priority = excluded.priority, tags = excluded.tags,
                       next_contact = excluded.next_contact, updated_at = excluded.updated_at""",
                (lead_id, data["priority"], json.dumps(data["tags"], ensure_ascii=False), data["next_contact"], _now()))
        return True

    def follow_ups(self) -> list[dict]:
        """Los prospectos que piden seguimiento hoy (sin calcular puntajes: es lo que consulta el menú seguido)."""
        rows = [dict(r) for r in self.conn.execute("SELECT id, name, list_id FROM leads")]
        return [{"id": r["id"], "name": r["name"], "status": r["status"], "priority": r["priority"],
                 "list_id": r["list_id"], "list_name": r["list_name"], "follow_up": r["follow_up"]}
                for r in self._attach_status(rows) if r["follow_up"]]

    # ------------------------------------------------------------------ Listas (solapas)

    def default_list_id(self) -> int:
        """La primera lista (donde entra lo que se guarda sin elegir lista)."""
        row = self.conn.execute("SELECT id FROM prospect_lists ORDER BY position, id LIMIT 1").fetchone()
        return int(row[0]) if row else 0

    def lists(self) -> list[dict]:
        """Las listas en orden, con cuántos prospectos tiene cada una y sus columnas (con cuántos hay en cada una)."""
        lists = [dict(r) for r in self.conn.execute(
            """SELECT l.id, l.name, l.description, l.position, l.created_at, COUNT(p.id) AS count
               FROM prospect_lists l LEFT JOIN leads p ON p.list_id = l.id
               GROUP BY l.id ORDER BY l.position, l.id""")]
        counts = [tuple(r) for r in self.conn.execute(
            """SELECT l.list_id, s.status, COUNT(*) FROM leads l LEFT JOIN prospect_status s ON s.id = l.id
               GROUP BY l.list_id, s.status""")]
        stage_map = self._stage_map()
        for current in lists:
            stages = [dict(s, count=0) for s in self._stages_of(current["id"], stage_map)]
            by_key = {s["key"]: s for s in stages}
            for list_id, status, n in counts:
                if list_id == current["id"]:  # sin estado (o con uno que la lista no tiene): se ven en la de entrada
                    (by_key.get(status) or _entry_stage(stages))["count"] += n
            current["stages"] = stages
        templates = self._template_map()
        for current in lists:
            current["templates"] = templates.get(current["id"], [])
        return lists

    def get_list(self, list_id: int) -> Optional[dict]:
        return next((l for l in self.lists() if l["id"] == list_id), None)

    def _clean_list_fields(self, name: Optional[str], description: Optional[str], exclude_id: Optional[int] = None):
        if name is not None:
            name = " ".join(name.split())[:60]
            if not name:
                raise ValueError("La lista necesita un nombre")
            clash = self.conn.execute(
                "SELECT 1 FROM prospect_lists WHERE name = ? COLLATE NOCASE AND id != ?", (name, exclude_id or 0)).fetchone()
            if clash:
                raise ValueError(f"Ya hay una lista que se llama «{name}»")
        if description is not None:
            description = description.strip()[:MAX_LIST_DESCRIPTION] or None
        return name, description

    def create_list(self, name: str, description: Optional[str] = None) -> dict:
        name, description = self._clean_list_fields(name, description or "")
        position = self.conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM prospect_lists").fetchone()[0]
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO prospect_lists (name, description, position, created_at) VALUES (?, ?, ?, ?)",
                (name, description, position, _now()))
            self._seed_stages(int(cur.lastrowid))
        return self.get_list(int(cur.lastrowid))

    def update_list(self, list_id: int, name: Optional[str] = None, description: Optional[str] = None) -> Optional[dict]:
        """Cambia lo que se pase (None = no cambia). Una descripción vacía la borra."""
        if self.get_list(list_id) is None:
            return None
        name, description_clean = self._clean_list_fields(name, description, exclude_id=list_id)
        with self.conn:
            if name is not None:
                self.conn.execute("UPDATE prospect_lists SET name = ? WHERE id = ?", (name, list_id))
            if description is not None:
                self.conn.execute("UPDATE prospect_lists SET description = ? WHERE id = ?", (description_clean, list_id))
        return self.get_list(list_id)

    def move_to_list(self, ids: Iterable[str], list_id: int, reason: str = "") -> int:
        """Pasa prospectos a otra lista con todo lo suyo (estado, notas, seguimiento). Queda en su historial.
        Siguen en su columna si la lista nueva la tiene (o tiene una que se llama igual); si no, quedan en la de
        entrada de esa lista."""
        target = self.get_list(list_id)
        if target is None:
            raise ValueError("No existe esa lista")
        names = {l["id"]: l["name"] for l in self.lists()}
        stage_map = self._stage_map()
        dest = self._stages_of(list_id, stage_map)
        dest_by_key = {s["key"]: s for s in dest}
        dest_by_label = {s["label"].casefold(): s for s in dest}
        ids = list(dict.fromkeys(ids))
        rows: list[dict] = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            rows += [dict(r) for r in self.conn.execute(
                f"""SELECT l.id, l.list_id, s.status FROM leads l LEFT JOIN prospect_status s ON s.id = l.id
                    WHERE l.id IN ({', '.join('?' for _ in chunk)})""", chunk)]
        moving = [r for r in rows if r["list_id"] != list_id]
        if not moving:
            return 0
        now = _now()
        statuses, events = [], []
        for r in moving:
            source = self._stages_of(r["list_id"], stage_map)
            old_key = r["status"] or _entry_stage(source)["key"]
            old = next((s for s in source if s["key"] == old_key), None)
            old_label = old["label"] if old else _DEFAULT_LABELS.get(old_key, old_key)
            new = dest_by_key.get(old_key) or dest_by_label.get(old_label.casefold())
            detail = f"Movido de la lista «{names.get(r['list_id'], '?')}» a «{target['name']}»{reason}"
            if new is None:
                new = _entry_stage(dest)
                detail += f": esa lista no tiene «{old_label}», quedó en «{new['label']}»"
            elif new["key"] != old_key:
                detail += f", a su columna «{new['label']}»"
            if (r["status"] is not None and new["key"] != r["status"]) or (r["status"] is None and not new["entry"]):
                statuses.append((r["id"], new["key"], now))
            events.append((r["id"], new["key"], detail, now))
        with self.conn:
            self.conn.executemany("UPDATE leads SET list_id = ? WHERE id = ?", [(list_id, r["id"]) for r in moving])
            self.conn.executemany(
                """INSERT INTO prospect_status (id, status, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at""", statuses)
            self.conn.executemany("INSERT INTO prospect_events (id, status, detail, at) VALUES (?, ?, ?, ?)", events)
        return len(moving)

    def delete_list(self, list_id: int, move_to: Optional[int] = None, delete_prospects: bool = False) -> dict:
        """Borra una lista. Si tiene prospectos, hay que decir a qué lista pasan (`move_to`) o confirmar que se
        borran con ella (`delete_prospects`, irreversible). La última lista no se puede borrar."""
        current = self.get_list(list_id)
        if current is None:
            raise LookupError("No existe esa lista")
        if len(self.lists()) == 1:
            raise ValueError("No se puede borrar la única lista")
        ids = [r[0] for r in self.conn.execute("SELECT id FROM leads WHERE list_id = ?", (list_id,))]
        moved = deleted = 0
        if ids:
            if move_to is not None:
                if move_to == list_id:
                    raise ValueError("Elegí otra lista para mover sus prospectos")
                moved = self.move_to_list(ids, move_to, reason=f" (se borró «{current['name']}»)")
            elif delete_prospects:
                deleted = self.delete_leads(ids)
            else:
                raise ValueError(f"La lista tiene {len(ids)} prospectos: elegí a qué lista pasan o confirmá que se borran")
        with self.conn:
            self.conn.execute("DELETE FROM prospect_lists WHERE id = ?", (list_id,))
            self.conn.execute("DELETE FROM prospect_stages WHERE list_id = ?", (list_id,))
            self.conn.execute("DELETE FROM list_templates WHERE list_id = ?", (list_id,))
        return {"moved": moved, "deleted": deleted}

    # ------------------------------------------------------------------ Mensajes guardados de cada lista

    @staticmethod
    def _template(row: sqlite3.Row) -> dict:
        return {k: row[k] for k in ("id", "list_id", "name", "channel", "subject", "body", "position", "created_at", "updated_at")}

    def _template_map(self) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = {}
        for r in self.conn.execute("SELECT * FROM list_templates ORDER BY list_id, position, id"):
            out.setdefault(r["list_id"], []).append(self._template(r))
        return out

    def templates(self, list_id: int) -> list[dict]:
        if self.conn.execute("SELECT 1 FROM prospect_lists WHERE id = ?", (list_id,)).fetchone() is None:
            raise LookupError("No existe esa lista")
        return self._template_map().get(list_id, [])

    def _get_template(self, list_id: int, template_id: int) -> dict:
        found = next((t for t in self.templates(list_id) if t["id"] == template_id), None)
        if found is None:
            raise LookupError("Esa lista no tiene ese mensaje")
        return found

    @staticmethod
    def _clean_template(name: Optional[str], channel: Optional[str], subject: Optional[str], body: Optional[str]):
        if name is not None:
            name = " ".join(name.split())[:60]
            if not name:
                raise ValueError("El mensaje necesita un nombre")
        if channel is not None and channel not in TEMPLATE_CHANNELS:
            raise ValueError(f"Canal desconocido: '{channel}'")
        if subject is not None:
            subject = " ".join(subject.split())[:150] or None
        if body is not None:
            body = body.strip()
            if not body:
                raise ValueError("El mensaje está vacío")
            if len(body) > MAX_TEMPLATE_BODY:
                raise ValueError(f"El mensaje es muy largo (hasta {MAX_TEMPLATE_BODY} caracteres)")
        return name, channel, subject, body

    def create_template(self, list_id: int, name: str, body: str, channel: str = "whatsapp",
                        subject: Optional[str] = None) -> dict:
        current = self.templates(list_id)
        if len(current) >= MAX_TEMPLATES:
            raise ValueError(f"Hasta {MAX_TEMPLATES} mensajes por lista")
        name, channel, subject, body = self._clean_template(name, channel, subject or "", body)
        position = max((t["position"] for t in current), default=-1) + 1
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO list_templates (list_id, name, channel, subject, body, position, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (list_id, name, channel, subject, body, position, _now()))
        return self._get_template(list_id, int(cur.lastrowid))

    def update_template(self, list_id: int, template_id: int, name: Optional[str] = None, channel: Optional[str] = None,
                        subject: Optional[str] = None, body: Optional[str] = None) -> dict:
        """Cambia lo que se pase (None = no cambia). Un asunto vacío lo borra."""
        self._get_template(list_id, template_id)
        name, channel, subject_clean, body = self._clean_template(name, channel, subject, body)
        changes = {k: v for k, v in (("name", name), ("channel", channel), ("body", body)) if v is not None}
        if subject is not None:
            changes["subject"] = subject_clean
        if changes:
            sets = ", ".join(f"{k} = ?" for k in changes)
            with self.conn:
                self.conn.execute(f"UPDATE list_templates SET {sets}, updated_at = ? WHERE id = ?",
                                  [*changes.values(), _now(), template_id])
        return self._get_template(list_id, template_id)

    def delete_template(self, list_id: int, template_id: int) -> None:
        self._get_template(list_id, template_id)
        with self.conn:
            self.conn.execute("DELETE FROM list_templates WHERE id = ?", (template_id,))

    def reorder_templates(self, list_id: int, template_ids: list[int]) -> list[dict]:
        current = self.templates(list_id)
        if sorted(template_ids) != sorted(t["id"] for t in current):
            raise ValueError("Mandá todos los mensajes de la lista, cada uno una vez, en el orden nuevo")
        with self.conn:
            self.conn.executemany("UPDATE list_templates SET position = ? WHERE id = ?",
                                  [(i, t) for i, t in enumerate(template_ids)])
        return self.templates(list_id)

    def copy_templates(self, list_id: int, from_list_id: int, template_ids: Optional[list[int]] = None) -> dict:
        """Copia mensajes de otra lista (todos, o los elegidos) al final de esta. Los que ya están iguales (mismo
        nombre y texto) se saltean; si solo coincide el nombre, la copia lleva "(2)"."""
        if list_id == from_list_id:
            raise ValueError("Elegí otra lista para copiar sus mensajes")
        source = self.templates(from_list_id)
        current = self.templates(list_id)
        if template_ids is not None:
            source = [t for t in source if t["id"] in set(template_ids)]
        copied = skipped = 0
        for t in source:
            if any(c["name"].casefold() == t["name"].casefold() and c["body"] == t["body"] for c in current):
                skipped += 1
                continue
            names = {c["name"].casefold() for c in current}
            name, n = t["name"], 2
            while name.casefold() in names:
                name, n = f"{t['name'][:55]} ({n})", n + 1
            current.append(self.create_template(list_id, name, t["body"], t["channel"], t["subject"]))
            copied += 1
        return {"copied": copied, "skipped": skipped}

    # ------------------------------------------------------------------ Columnas del tablero (propias de cada lista)

    def _stage_map(self) -> dict[int, list[dict]]:
        """Las columnas guardadas de cada lista, en orden: {list_id: [columna, ...]}."""
        out: dict[int, list[dict]] = {}
        for r in self.conn.execute("SELECT * FROM prospect_stages ORDER BY list_id, position, id"):
            stage = dict(r)
            stage["open"], stage["entry"] = bool(stage["open"]), bool(stage["entry"])
            out.setdefault(stage["list_id"], []).append(stage)
        return out

    def _stages_of(self, list_id: Optional[int], stage_map: Optional[dict] = None) -> list[dict]:
        """Las columnas de una lista (las de siempre si todavía no tiene las suyas)."""
        stages = (stage_map if stage_map is not None else self._stage_map()).get(list_id)
        return stages or _default_stages(list_id)

    def stages(self, list_id: int) -> list[dict]:
        """Las columnas de una lista en orden, con cuántos prospectos hay en cada una."""
        current = self.get_list(list_id)
        if current is None:
            raise LookupError("No existe esa lista")
        return current["stages"]

    def _stage(self, list_id: int, stage_id: int) -> dict:
        stage = next((s for s in self.stages(list_id) if s["id"] == stage_id), None)
        if stage is None:
            raise LookupError("Esa lista no tiene esa columna")
        return stage

    def _clean_stage_fields(self, list_id: int, label: Optional[str], color: Optional[str],
                            exclude_id: Optional[int] = None):
        if label is not None:
            label = " ".join(label.split())[:MAX_STAGE_LABEL]
            if not label:
                raise ValueError("La columna necesita un nombre")
            clash = self.conn.execute(
                "SELECT 1 FROM prospect_stages WHERE list_id = ? AND label = ? COLLATE NOCASE AND id != ?",
                (list_id, label, exclude_id or 0)).fetchone()
            if clash:
                raise ValueError(f"Esta lista ya tiene una columna «{label}»")
        if color is not None:
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ValueError("Color inválido: usá el formato #rrggbb")
            color = color.lower()
        return label, color

    def create_stage(self, list_id: int, label: str, color: Optional[str] = None, open_: bool = True) -> dict:
        """Agrega una columna al final del tablero de la lista. Devuelve la columna."""
        current = self.stages(list_id)
        if len(current) >= MAX_STAGES:
            raise ValueError(f"Hasta {MAX_STAGES} columnas por lista")
        label, color = self._clean_stage_fields(list_id, label, color)
        used = {s["color"] for s in current}
        color = color or next((c for c in STAGE_COLORS if c not in used), STAGE_COLORS[0])
        key = _stage_key(label, {s["key"] for s in current})
        position = max((s["position"] for s in current), default=-1) + 1
        with self.conn:
            cur = self.conn.execute(
                """INSERT INTO prospect_stages (list_id, key, label, color, help, position, open, entry)
                   VALUES (?, ?, ?, ?, NULL, ?, ?, 0)""", (list_id, key, label, color, position, int(open_)))
        return self._stage(list_id, int(cur.lastrowid))

    def update_stage(self, list_id: int, stage_id: int, label: Optional[str] = None, color: Optional[str] = None,
                     open_: Optional[bool] = None) -> dict:
        """Cambia lo que se pase (None = no cambia). Renombrar cambia solo el nombre: los prospectos siguen ahí."""
        stage = self._stage(list_id, stage_id)
        label, color = self._clean_stage_fields(list_id, label, color, exclude_id=stage_id)
        with self.conn:
            if label is not None and label != stage["label"]:
                self.conn.execute("UPDATE prospect_stages SET label = ?, help = NULL WHERE id = ?", (label, stage_id))
            if color is not None:
                self.conn.execute("UPDATE prospect_stages SET color = ? WHERE id = ?", (color, stage_id))
            if open_ is not None:
                self.conn.execute("UPDATE prospect_stages SET open = ? WHERE id = ?", (int(open_), stage_id))
        return self._stage(list_id, stage_id)

    def reorder_stages(self, list_id: int, stage_ids: list[int]) -> list[dict]:
        """Ordena las columnas de la lista: `stage_ids` son todas, en el orden nuevo."""
        current = self.stages(list_id)
        if sorted(stage_ids) != sorted(s["id"] for s in current):
            raise ValueError("Mandá todas las columnas de la lista, cada una una vez, en el orden nuevo")
        with self.conn:
            self.conn.executemany("UPDATE prospect_stages SET position = ? WHERE id = ?",
                                  [(i, stage_id) for i, stage_id in enumerate(stage_ids)])
        return self.stages(list_id)

    def delete_stage(self, list_id: int, stage_id: int, move_to: Optional[int] = None) -> dict:
        """Borra una columna. Si tiene prospectos, hay que decir a qué columna de la lista pasan (`move_to`):
        queda en el historial de cada uno. La de entrada no se borra."""
        stage = self._stage(list_id, stage_id)
        if stage["entry"]:
            raise ValueError(f"«{stage['label']}» es la columna de entrada (ahí caen los prospectos nuevos): "
                             "se puede renombrar o mover, pero no borrar")
        ids = [r[0] for r in self.conn.execute(
            "SELECT l.id FROM leads l JOIN prospect_status s ON s.id = l.id WHERE l.list_id = ? AND s.status = ?",
            (list_id, stage["key"]))]
        target = None
        if ids:
            if move_to is None:
                raise ValueError(f"La columna tiene {len(ids)} prospectos: elegí a qué columna pasan")
            if move_to == stage_id:
                raise ValueError("Elegí otra columna para pasar sus prospectos")
            target = next((s for s in self.stages(list_id) if s["id"] == move_to), None)
            if target is None:
                raise ValueError("La columna a la que pasan tiene que ser de la misma lista")
        now = _now()
        with self.conn:
            if target is not None:
                self.conn.executemany("UPDATE prospect_status SET status = ?, updated_at = ? WHERE id = ?",
                                      [(target["key"], now, i) for i in ids])
                self.conn.executemany(
                    "INSERT INTO prospect_events (id, status, detail, at) VALUES (?, ?, ?, ?)",
                    [(i, target["key"], f"Se borró la columna «{stage['label']}»: pasó a «{target['label']}»", now)
                     for i in ids])
            self.conn.execute("DELETE FROM prospect_stages WHERE id = ?", (stage_id,))
        return {"moved": len(ids)}

    def update_prospect(self, lead_id: str, status: Optional[str] = None, note: Optional[str] = None) -> bool:
        """Cambia el estado de un prospecto (cada cambio queda en el historial) y, si viene, suma una nota.
        Devuelve False si el prospecto no existe."""
        lead = self.conn.execute("SELECT list_id FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if lead is None:
            return False
        stages = self._stages_of(lead["list_id"])
        if status is not None and status not in {s["key"] for s in stages}:
            raise ValueError(f"Estado desconocido: '{status}' (no es una columna de la lista del prospecto)")
        if note and note.strip():
            self.add_note(lead_id, note)
        if status is None:  # sin estado nuevo no se toca la columna (ni desde cuándo está en ella)
            return True
        current = self.conn.execute("SELECT status FROM prospect_status WHERE id = ?", (lead_id,)).fetchone()
        old_status = current["status"] if current else _entry_stage(stages)["key"]
        new_status = status or old_status
        if current and new_status == old_status:
            return True
        now = _now()
        with self.conn:
            self.conn.execute(
                """INSERT INTO prospect_status (id, status, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET status = excluded.status,
                       updated_at = CASE WHEN prospect_status.status = excluded.status
                                         THEN prospect_status.updated_at ELSE excluded.updated_at END""",
                (lead_id, new_status, now),
            )
            if new_status != old_status:
                self.conn.execute("INSERT INTO prospect_events (id, status, detail, at) VALUES (?, ?, ?, ?)",
                                  (lead_id, new_status, f"Antes: {old_status}", now))
        return True

    # ------------------------------------------------------------------ Notas de prospectos

    @staticmethod
    def _note(row: sqlite3.Row) -> dict:
        return {"id": row["seq"], "text": row["text"], "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def notes(self, lead_id: str) -> list[dict]:
        """Las notas del prospecto, de la más nueva a la más vieja."""
        return [self._note(r) for r in self.conn.execute(
            "SELECT * FROM prospect_notes WHERE id = ? ORDER BY seq DESC", (lead_id,))]

    def add_note(self, lead_id: str, text: str) -> Optional[dict]:
        """Suma una nota con la fecha de hoy. None si el prospecto no existe."""
        text = text.strip()
        if not text:
            raise ValueError("La nota está vacía")
        if self.conn.execute("SELECT 1 FROM leads WHERE id = ?", (lead_id,)).fetchone() is None:
            return None
        with self.conn:
            cur = self.conn.execute("INSERT INTO prospect_notes (id, text, created_at) VALUES (?, ?, ?)", (lead_id, text, _now()))
        return self._note(self.conn.execute("SELECT * FROM prospect_notes WHERE seq = ?", (cur.lastrowid,)).fetchone())

    def edit_note(self, lead_id: str, note_id: int, text: str) -> Optional[dict]:
        """Corrige una nota: conserva cuándo se escribió y registra cuándo se editó. None si no existe."""
        text = text.strip()
        if not text:
            raise ValueError("La nota está vacía")
        row = self.conn.execute("SELECT * FROM prospect_notes WHERE seq = ? AND id = ?", (note_id, lead_id)).fetchone()
        if row is None:
            return None
        if row["text"] != text:
            with self.conn:
                self.conn.execute("UPDATE prospect_notes SET text = ?, updated_at = ? WHERE seq = ?", (text, _now(), note_id))
        return self._note(self.conn.execute("SELECT * FROM prospect_notes WHERE seq = ?", (note_id,)).fetchone())

    def prospect_events(self, lead_id: str) -> list[dict]:
        """Historial del prospecto, del más nuevo al más viejo."""
        return [dict(r) for r in self.conn.execute(
            "SELECT status, detail, at FROM prospect_events WHERE id = ? ORDER BY seq DESC", (lead_id,))]

    # ------------------------------------------------------------------ Señales cargadas a mano

    def manual_signals(self, ids: Iterable[str]) -> dict[str, dict]:
        ids = list(dict.fromkeys(ids))
        out: dict[str, dict] = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            out.update({r["id"]: {"instagram": r["instagram"]} for r in self.conn.execute(
                f"SELECT * FROM manual_signals WHERE id IN ({', '.join('?' for _ in chunk)})", chunk)})
        return out

    def set_instagram(self, lead_id: str, value: Optional[str]) -> None:
        """Lo que se vio a mano en su Instagram (activo | poco_activo | no_tiene). None o vacío = sin revisar.
        Va por id de negocio, no de prospecto: sirve también para los resultados de una búsqueda."""
        value = value or None
        if value is not None and value not in INSTAGRAM_STATES:
            raise ValueError(f"Valor de Instagram desconocido: '{value}'")
        with self.conn:
            if value is None:
                self.conn.execute("DELETE FROM manual_signals WHERE id = ?", (lead_id,))
            else:
                self.conn.execute(
                    """INSERT INTO manual_signals (id, instagram, updated_at) VALUES (?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET instagram = excluded.instagram, updated_at = excluded.updated_at""",
                    (lead_id, value, _now()))

    def stats(self) -> dict:
        total, avg = self.conn.execute(
            "SELECT COUNT(*), COALESCE(AVG(lead_score), 0) FROM leads"
        ).fetchone()
        by_type = dict(
            self.conn.execute("SELECT website_type, COUNT(*) FROM leads GROUP BY website_type").fetchall()
        )
        by_category = dict(
            self.conn.execute(
                "SELECT query_category, COUNT(*) FROM leads GROUP BY query_category ORDER BY 2 DESC"
            ).fetchall()
        )
        return {"total": total, "avg_score": round(avg, 1), "by_type": by_type, "by_category": by_category}

    # ------------------------------------------------------------------ Reputación

    def save_reputation(self, lead_id: str, rep: Reputation) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO reputation (id, stars, topics, reviews, updated_at) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET stars = excluded.stars, topics = excluded.topics,
                       reviews = excluded.reviews, updated_at = excluded.updated_at""",
                (
                    lead_id,
                    json.dumps({str(k): v for k, v in rep.stars.items()}),
                    json.dumps([[t, c] for t, c in rep.topics], ensure_ascii=False),
                    json.dumps([r.model_dump() for r in rep.reviews], ensure_ascii=False),
                    _now(),
                ),
            )

    def get_reputations(self, ids: Iterable[str]) -> dict[str, Reputation]:
        ids = list(dict.fromkeys(ids))
        out: dict[str, Reputation] = {}
        for i in range(0, len(ids), 500):  # SQLite limita la cantidad de parámetros por consulta
            chunk = ids[i:i + 500]
            rows = self.conn.execute(
                f"SELECT * FROM reputation WHERE id IN ({', '.join('?' for _ in chunk)})", chunk
            )
            out.update({r["id"]: _reputation_from_row(r) for r in rows})
        return out

    def _attach_reputation(self, rows: list[dict]) -> list[dict]:
        """Agrega `reputation` (dict público o None) a cada fila, con una sola consulta."""
        reps = self.get_reputations(r["id"] for r in rows)
        for r in rows:
            rep = reps.get(r["id"])
            r["reputation"] = rep.to_public() if rep else None
        return rows

    def _enrich(self, rows: list[dict]) -> list[dict]:
        """Reputación, señales cargadas a mano y el puntaje de prospección (`prospect_score`) de cada fila."""
        self._attach_reputation(rows)
        if not rows:
            return rows
        ids = [r["id"] for r in rows]
        manual = self.manual_signals(ids)
        pains: dict[str, dict] = {}
        if self.pains is not None:
            try:
                pains = self.pains(ids)
            except Exception:  # sin las quejas leídas el puntaje sale igual, con menos confianza
                pains = {}
        for r in rows:
            r["instagram"] = (manual.get(r["id"]) or {}).get("instagram")
            r["prospect_score"] = score_prospect(r, r.get("reputation"), pains.get(r["id"]), r["instagram"])
        return rows

    # ------------------------------------------------------------------ Búsquedas y resultados

    def create_run(self, categories: list[str], zone: str, params: Optional[dict] = None) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO search_runs (started_at, categories, zone, params) VALUES (?, ?, ?, ?)",
                (_now(), json.dumps(categories, ensure_ascii=False), zone,
                 json.dumps(params or {}, ensure_ascii=False)),
            )
        return int(cur.lastrowid)

    def set_run_label(self, run_id: int, label: Optional[str]) -> bool:
        """Nombre a mano para encontrar la búsqueda después (por ejemplo, "Ferreterías · criterio nuevo").
        Vacío o None = usar la zona, como antes. Devuelve False si la búsqueda no existe."""
        label = (label or "").strip() or None
        with self.conn:
            cur = self.conn.execute("UPDATE search_runs SET label = ? WHERE id = ?", (label, run_id))
        return cur.rowcount > 0

    def finish_run(self, run_id: int, status: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE search_runs SET status = ?, finished_at = ? WHERE id = ?", (status, _now(), run_id)
            )

    def set_run_center(self, run_id: int, lat: float, lon: float) -> None:
        """Guarda el centro geolocalizado (búsquedas por texto con radio) para dibujar la zona."""
        row = self.conn.execute("SELECT params FROM search_runs WHERE id = ?", (run_id,)).fetchone()
        params = json.loads(row[0] or "{}") if row else {}
        params.update(lat=lat, lon=lon)
        with self.conn:
            self.conn.execute("UPDATE search_runs SET params = ? WHERE id = ?",
                              (json.dumps(params, ensure_ascii=False), run_id))

    def mark_stale_runs(self, run_id: Optional[int] = None, status: str = "stopped") -> None:
        """Cierra corridas que quedaron en 'running' (proceso detenido a la fuerza)."""
        sql = "UPDATE search_runs SET status = ?, finished_at = ? WHERE status = 'running'"
        params: list = [status, _now()]
        if run_id is not None:
            sql += " AND id = ?"
            params.append(run_id)
        with self.conn:
            self.conn.execute(sql, params)

    def add_result(self, run_id: int, lead: LeadRecord, distance_km: Optional[float] = None) -> None:
        row = _lead_row(lead)
        row.update(run_id=run_id, distance_km=distance_km)
        cols = ("run_id", *COLUMNS, "distance_km")
        with self.conn:
            self.conn.execute(
                f"INSERT OR REPLACE INTO run_results ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})",
                row,
            )

    def get_run(self, run_id: int) -> Optional[dict]:
        row = self.conn.execute(
            f"""SELECT r.*, COUNT(rr.id) AS results_count, {_NO_WEB_COUNT}
               FROM search_runs r LEFT JOIN run_results rr ON rr.run_id = r.id
               WHERE r.id = ? GROUP BY r.id""",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["categories"] = json.loads(d["categories"])
        d["params"] = json.loads(d["params"] or "{}")
        return d

    def list_runs(self, limit: int = 100) -> list[dict]:
        rows = self.conn.execute(
            f"""SELECT r.*, COUNT(rr.id) AS results_count, {_NO_WEB_COUNT}
               FROM search_runs r LEFT JOIN run_results rr ON rr.run_id = r.id
               GROUP BY r.id ORDER BY r.id DESC LIMIT ?""",
            (limit,),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["categories"] = json.loads(d["categories"])
            d["params"] = json.loads(d["params"] or "{}")
            out.append(d)
        return out

    def run_results(self, run_id: int) -> list[dict]:
        """Resultados de una búsqueda, con `saved=True` si ya están en Mis prospectos."""
        rows = _clean_rows(self.conn.execute(
            """SELECT rr.*, (l.id IS NOT NULL) AS saved, l.list_id AS saved_list_id
               FROM run_results rr LEFT JOIN leads l ON l.id = rr.id
               WHERE rr.run_id = ? ORDER BY rr.lead_score DESC, rr.reviews_count DESC""",
            (run_id,),
        ))
        for r in rows:
            r["saved"] = bool(r["saved"])
        return self._enrich(rows)

    def new_run_results(self, run_id: int, after_rowid: int = 0) -> list[dict]:
        """Resultados agregados a una búsqueda después de `after_rowid` (para el progreso en vivo).

        Cada fila trae `_rowid`: el mayor valor es el cursor para la próxima consulta.
        """
        rows = _clean_rows(self.conn.execute(
            """SELECT rr.rowid AS _rowid, rr.*, (l.id IS NOT NULL) AS saved, l.list_id AS saved_list_id
               FROM run_results rr LEFT JOIN leads l ON l.id = rr.id
               WHERE rr.run_id = ? AND rr.rowid > ? ORDER BY rr.rowid""",
            (run_id, after_rowid),
        ))
        for r in rows:
            r["saved"] = bool(r["saved"])
        return self._enrich(rows)

    def save_results(self, run_id: int, ids: Iterable[str], list_id: Optional[int] = None,
                     move_existing: bool = False) -> int:
        """Copia resultados seleccionados de una búsqueda a Mis prospectos (a la lista `list_id`)."""
        return self.save_results_report(run_id, ids, list_id, move_existing)["saved"]

    def save_results_report(self, run_id: int, ids: Iterable[str], list_id: Optional[int] = None,
                            move_existing: bool = False) -> dict:
        ids = list(ids)
        if not ids:
            return self.save_to_list([], "", list_id, move_existing)
        rows = self.conn.execute(
            f"SELECT {', '.join(COLUMNS)} FROM run_results WHERE run_id = ? AND id IN ({', '.join('?' for _ in ids)})",
            [run_id, *ids],
        )
        return self.save_to_list([dict(r) for r in rows], f"Guardado desde la búsqueda #{run_id}", list_id, move_existing)

    def save_rows(self, rows: list[dict], detail: str, list_id: Optional[int] = None, move_existing: bool = False) -> int:
        """Copia negocios (filas con las columnas de un resultado) a Mis prospectos. Devuelve cuántos."""
        return self.save_to_list(rows, detail, list_id, move_existing)["saved"]

    def save_to_list(self, rows: list[dict], detail: str, list_id: Optional[int] = None,
                     move_existing: bool = False) -> dict:
        """Guarda negocios en una lista (sin lista = la primera). Los nuevos arrancan en la columna de entrada con `detail` en su
        historial. Los que ya estaban actualizan sus datos y no pierden su estado ni sus notas; si estaban en otra
        lista, se mudan solo con `move_existing` (si no, vuelven en `elsewhere` para preguntar)."""
        target = list_id or self.default_list_id()
        if self.get_list(target) is None:
            raise ValueError("No existe esa lista")
        data = [{c: (json.dumps(r.get(c)) if isinstance(r.get(c), dict) else r.get(c)) for c in COLUMNS} for r in rows]
        report = {"saved": len(data), "list_id": target, "new": [], "moved": [], "elsewhere": []}
        if not data:
            return report
        before = {r["id"]: r["list_id"] for r in self.conn.execute("SELECT id, list_id FROM leads")}
        entry = _entry_stage(self._stages_of(target))["key"]
        self._upsert_rows(data, target)
        now = _now()
        report["new"] = [r["id"] for r in data if r["id"] not in before]
        with self.conn:
            self.conn.executemany("INSERT INTO prospect_events (id, status, detail, at) VALUES (?, ?, ?, ?)",
                                  [(i, entry, detail, now) for i in report["new"]])
        others = [r for r in data if r["id"] in before and before[r["id"]] != target]
        if others and move_existing:
            self.move_to_list([r["id"] for r in others], target)
            report["moved"] = [r["id"] for r in others]
        elif others:
            names = {l["id"]: l["name"] for l in self.lists()}
            report["elsewhere"] = [{"id": r["id"], "name": r["name"], "list_id": before[r["id"]],
                                    "list_name": names.get(before[r["id"]])} for r in others]
        return report

    def add_manual(self, lead: LeadRecord, detail: str = "Agregado a mano", list_id: Optional[int] = None) -> bool:
        """Agrega (o actualiza) un prospecto por fuera de una búsqueda, por ejemplo desde un link de Maps
        pegado a mano. Devuelve True si ya estaba guardado (se actualizan sus datos; no se reinicia su
        estado ni sus notas, ni se cambia de lista)."""
        existed = lead.id in self.saved_ids()
        self.save_to_list([_lead_row(lead)], detail, list_id)
        return existed

    def delete_run(self, run_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM run_results WHERE run_id = ?", (run_id,))
            self.conn.execute("DELETE FROM search_runs WHERE id = ?", (run_id,))


def write_leads(rows: list[dict], target: Union[Path, BinaryIO], fmt: str) -> None:
    """Escribe los leads como 'xlsx' o 'csv' en una ruta o en un buffer binario."""
    import pandas as pd

    extra = [c for c in ("distance_km", "list_name", "status", "status_label", "priority", "tags", "next_contact",
                         "note", "note_at")
             if rows and c in rows[0]]
    df = pd.DataFrame(rows, columns=[c for c in COLUMNS if c != "maps_profile"] + extra)
    if "tags" in df.columns:
        df["tags"] = [", ".join(r.get("tags") or []) for r in rows]
    if rows and "contacts" in rows[0]:
        df["mails"] = [", ".join(c["value"] for c in r.get("contacts") or [] if c["kind"] == "email") for r in rows]
        df["otros_contactos"] = [", ".join(f"{c['value']}{' (' + c['label'] + ')' if c.get('label') else ''}"
                                           for c in r.get("contacts") or [] if c["kind"] != "email") for r in rows]
    if rows and any(r.get("prospect_score") for r in rows):
        scores = [r.get("prospect_score") or {} for r in rows]
        df.insert(df.columns.get_loc("lead_score") + 1, "prioridad", [s.get("priority") for s in scores])
        df.insert(df.columns.get_loc("prioridad") + 1, "necesidad", [s.get("need") for s in scores])
        df.insert(df.columns.get_loc("necesidad") + 1, "propension", [s.get("propensity") for s in scores])
        df.insert(df.columns.get_loc("propension") + 1, "cuadrante", [s.get("quadrant") for s in scores])
        df["instagram"] = [r.get("instagram") for r in rows]
    if rows and any(r.get("reputation") for r in rows):
        for stars in range(1, 6):
            df[f"resenas_{stars}_estrellas"] = [(r.get("reputation") or {}).get("stars", {}).get(str(stars)) for r in rows]
        df["ratio_quejas"] = [(r.get("reputation") or {}).get("negative_ratio") for r in rows]
        df["ratio_recomendacion"] = [(r.get("reputation") or {}).get("positive_ratio") for r in rows]
        df["temas"] = [
            ", ".join(f"{t['topic']} ({t['count']})" for t in (r.get("reputation") or {}).get("topics", []))
            for r in rows
        ]
    if fmt == "csv":
        df.to_csv(target, index=False, encoding="utf-8-sig")
    elif fmt == "xlsx":
        with pd.ExcelWriter(target, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="leads")
            ws = writer.sheets["leads"]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for idx, col in enumerate(df.columns, start=1):
                longest = max([len(str(col))] + [len(str(v)) for v in df[col].head(500) if v is not None])
                ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = min(max(10, longest + 2), 60)
    else:
        raise ValueError(f"Formato no soportado: '{fmt}'. Usá xlsx o csv")


def export_leads(rows: list[dict], output: Path) -> Path:
    """Exporta a .xlsx o .csv según la extensión del archivo de salida."""
    output = Path(output)
    fmt = output.suffix.lower().lstrip(".")
    if fmt not in ("xlsx", "csv"):
        raise ValueError(f"Formato no soportado: '.{fmt}'. Usá .xlsx o .csv")
    output.parent.mkdir(parents=True, exist_ok=True)
    write_leads(rows, output, fmt)
    return output


def leads_to_bytes(rows: list[dict], fmt: str) -> bytes:
    buffer = io.BytesIO()
    write_leads(rows, buffer, fmt)
    return buffer.getvalue()
