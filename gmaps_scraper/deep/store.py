"""Base SQLite del análisis profundo (data/deep.db): reseñas, problemas detectados e informes.

Está separada de leads.db a propósito: es un corpus grande de texto de terceros que se puede borrar
o regenerar sin tocar los prospectos. Sin esta base cada análisis volvería a pagar a Apify y a gastar
tokens de Groq: acá queda cada reseña y su clasificación, así solo se procesa lo que falta.

Cada operación abre su propia conexión (barata en SQLite) y la base va en modo WAL: el análisis puede
escribir mientras la API lee. No se guarda ningún dato personal de los autores de las reseñas.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
    lead_id       TEXT PRIMARY KEY,           -- id estable del negocio (el mismo de leads.db)
    name          TEXT NOT NULL,
    sector        TEXT NOT NULL,              -- rubro buscado
    fid           TEXT,                       -- id de ficha de Maps (0x..:0x..): vincula con lo que devuelve Apify
    cid           TEXT,
    maps_url      TEXT,
    reviews_total INTEGER,
    stars         TEXT,                       -- JSON: cantidad de reseñas por estrella (1 a 5)
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_businesses_sector ON businesses (sector);
CREATE INDEX IF NOT EXISTS idx_businesses_fid ON businesses (fid);

CREATE TABLE IF NOT EXISTS reviews (
    review_id     TEXT PRIMARY KEY,           -- id de la reseña en Google (no identifica personas)
    lead_id       TEXT NOT NULL REFERENCES businesses (lead_id) ON DELETE CASCADE,
    stars         INTEGER,
    text          TEXT,
    published_at  TEXT,
    owner_replied INTEGER NOT NULL DEFAULT 0,
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_lead ON reviews (lead_id);

CREATE TABLE IF NOT EXISTS analyses (         -- una fila por reseña analizada, tenga o no problemas
    review_id   TEXT PRIMARY KEY REFERENCES reviews (review_id) ON DELETE CASCADE,
    version     TEXT NOT NULL,                -- versión del prompt: si cambia, se vuelve a clasificar
    model       TEXT,
    analyzed_at TEXT NOT NULL,
    problems    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS problems (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id TEXT NOT NULL REFERENCES reviews (review_id) ON DELETE CASCADE,
    theme     INTEGER NOT NULL,
    label     TEXT NOT NULL,
    gravity   INTEGER NOT NULL DEFAULT 1,
    quote     TEXT                            -- oraciones citadas, con el texto exacto de la reseña
);
CREATE INDEX IF NOT EXISTS idx_problems_review ON problems (review_id);
CREATE INDEX IF NOT EXISTS idx_problems_theme_label ON problems (theme, label);

CREATE TABLE IF NOT EXISTS label_groups (     -- unificación de etiquetas parecidas (se calcula una vez y se reutiliza)
    sector    TEXT NOT NULL,
    theme     INTEGER NOT NULL,
    label     TEXT NOT NULL,
    canonical TEXT NOT NULL,
    PRIMARY KEY (sector, theme, label)
);

-- Cupo diario de Groq: Groq no informa cuánto queda, así que se lleva la cuenta (ver deep/budget.py).
CREATE TABLE IF NOT EXISTS llm_usage (         -- tokens que contaron para el cupo en cada llamada
    at      REAL NOT NULL,                     -- segundos epoch
    tokens  INTEGER NOT NULL,
    reviews INTEGER NOT NULL DEFAULT 0         -- reseñas clasificadas en esa llamada (0 = unificación)
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_at ON llm_usage (at);
CREATE TABLE IF NOT EXISTS llm_limits (        -- lo que dijo Groq al cortar por cupo diario ("Used 199241")
    at          REAL NOT NULL,
    used        INTEGER NOT NULL,
    daily_limit INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (             -- corridas del análisis profundo
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running',   -- running | done | stopped | error
    params      TEXT NOT NULL DEFAULT '{}',
    progress    TEXT NOT NULL DEFAULT '{}',
    report      TEXT,
    error       TEXT,
    cost_usd    REAL NOT NULL DEFAULT 0
);
"""

JSON_FIELDS = ("params", "progress", "report")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _chunks(items: list, size: int = 500) -> Iterator[list]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


class DeepStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ negocios

    def upsert_business(
        self, lead_id: str, name: str, sector: str, *, fid: Optional[str] = None, cid: Optional[str] = None,
        maps_url: Optional[str] = None, reviews_total: Optional[int] = None, stars: Optional[dict] = None,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO businesses (lead_id, name, sector, fid, cid, maps_url, reviews_total, stars, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(lead_id) DO UPDATE SET name = excluded.name, sector = excluded.sector, fid = excluded.fid,
                       cid = excluded.cid, maps_url = excluded.maps_url, reviews_total = excluded.reviews_total,
                       stars = excluded.stars, updated_at = excluded.updated_at""",
                (lead_id, name, sector, fid, cid, maps_url, reviews_total,
                 json.dumps({str(k): v for k, v in (stars or {}).items()}), _now()),
            )

    def businesses(self, lead_ids: Optional[Iterable[str]] = None, sector: Optional[str] = None) -> list[dict]:
        sql, params = "SELECT * FROM businesses WHERE 1=1", []
        if sector:
            sql += " AND sector = ? COLLATE NOCASE"
            params.append(sector)
        with self._conn() as conn:
            rows = [dict(r) for r in conn.execute(sql, params)]
        if lead_ids is not None:
            wanted = set(lead_ids)
            rows = [r for r in rows if r["lead_id"] in wanted]
        for r in rows:
            r["stars"] = {int(k): v for k, v in json.loads(r["stars"] or "{}").items()}
        return rows

    # ------------------------------------------------------------------ reseñas

    def add_reviews(self, lead_id: str, reviews: list[dict]) -> int:
        """Guarda reseñas nuevas (las ya conocidas no se tocan). Devuelve cuántas eran nuevas."""
        now = _now()
        rows = [
            (r["review_id"], lead_id, r.get("stars"), r.get("text"), r.get("published_at"),
             1 if r.get("owner_replied") else 0, now)
            for r in reviews if r.get("review_id")
        ]
        with self._conn() as conn:
            before = conn.total_changes
            conn.executemany(
                """INSERT OR IGNORE INTO reviews (review_id, lead_id, stars, text, published_at, owner_replied, fetched_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""", rows)
            return conn.total_changes - before

    def review_counts(self, max_stars: int = 3) -> dict[str, int]:
        """Reseñas negativas (hasta `max_stars`) ya guardadas por negocio: lo que no hace falta volver a pedir."""
        with self._conn() as conn:
            return {r["lead_id"]: r["n"] for r in conn.execute(
                "SELECT lead_id, COUNT(*) AS n FROM reviews WHERE stars <= ? GROUP BY lead_id", (max_stars,))}

    def pending_reviews(self, version: str, lead_ids: Iterable[str], max_stars: int = 3, min_chars: int = 20) -> list[dict]:
        """Reseñas negativas con texto que todavía no se analizaron con esta versión del prompt."""
        out: list[dict] = []
        with self._conn() as conn:
            for chunk in _chunks(list(lead_ids)):
                marks = ", ".join("?" for _ in chunk)
                out += [dict(r) for r in conn.execute(
                    f"""SELECT r.review_id, r.lead_id, r.stars, r.text, r.published_at
                        FROM reviews r LEFT JOIN analyses a ON a.review_id = r.review_id AND a.version = ?
                        WHERE a.review_id IS NULL AND r.stars <= ? AND LENGTH(TRIM(COALESCE(r.text, ''))) >= ?
                          AND r.lead_id IN ({marks})""", [version, max_stars, min_chars, *chunk])]
        return out

    # ------------------------------------------------------------------ análisis

    def save_analyses(self, version: str, model: str, results: list[tuple[str, list[dict]]]) -> None:
        """Guarda de una vez el resultado de un lote: [(review_id, [{theme, label, gravity, quote}, ...]), ...]."""
        now = _now()
        with self._conn() as conn:
            for review_id, problems in results:
                conn.execute("DELETE FROM problems WHERE review_id = ?", (review_id,))
                conn.execute(
                    """INSERT INTO analyses (review_id, version, model, analyzed_at, problems) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(review_id) DO UPDATE SET version = excluded.version, model = excluded.model,
                           analyzed_at = excluded.analyzed_at, problems = excluded.problems""",
                    (review_id, version, model, now, len(problems)))
                conn.executemany(
                    "INSERT INTO problems (review_id, theme, label, gravity, quote) VALUES (?, ?, ?, ?, ?)",
                    [(review_id, p["theme"], p["label"], p.get("gravity", 1), p.get("quote")) for p in problems])

    def analyzed_reviews(self, version: str, lead_ids: Optional[Iterable[str]] = None) -> list[dict]:
        """Una fila por reseña analizada (con o sin problemas), con los datos del negocio."""
        with self._conn() as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT r.review_id, r.lead_id, r.stars, r.published_at, r.owner_replied, b.name AS business, b.sector
                   FROM analyses a JOIN reviews r ON r.review_id = a.review_id
                   JOIN businesses b ON b.lead_id = r.lead_id WHERE a.version = ?""", (version,))]
        if lead_ids is not None:
            wanted = set(lead_ids)
            rows = [r for r in rows if r["lead_id"] in wanted]
        return rows

    def last_fetched(self) -> dict[str, str]:
        """Cuándo se descargaron por última vez las reseñas de cada negocio: hasta esa fecha llegan sus datos."""
        with self._conn() as conn:
            return {r[0]: r[1] for r in conn.execute("SELECT lead_id, MAX(fetched_at) FROM reviews GROUP BY lead_id")}

    # ------------------------------------------------------------------ cupo de Groq

    def add_usage(self, at: float, tokens: int, reviews: int = 0) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO llm_usage (at, tokens, reviews) VALUES (?, ?, ?)", (at, tokens, reviews))

    def usage_since(self, since: float) -> list[tuple[float, int]]:
        with self._conn() as conn:
            return [(r[0], r[1]) for r in conn.execute("SELECT at, tokens FROM llm_usage WHERE at > ? ORDER BY at", (since,))]

    def usage_totals(self, since: float) -> tuple[int, int]:
        """(tokens, reseñas) desde `since`: sirve para medir cuántos tokens lleva cada reseña."""
        with self._conn() as conn:
            row = conn.execute("SELECT COALESCE(SUM(tokens), 0), COALESCE(SUM(reviews), 0) FROM llm_usage WHERE at > ?",
                               (since,)).fetchone()
        return int(row[0]), int(row[1])

    def add_limit(self, at: float, used: int, daily_limit: int) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO llm_limits (at, used, daily_limit) VALUES (?, ?, ?)", (at, used, daily_limit))

    def last_limit(self) -> Optional[tuple[float, int, int]]:
        with self._conn() as conn:
            row = conn.execute("SELECT at, used, daily_limit FROM llm_limits ORDER BY at DESC LIMIT 1").fetchone()
        return (row[0], row[1], row[2]) if row else None

    def seed_usage(self, since: float, per_review: int) -> int:
        """La primera vez, reconstruye el uso reciente con lo ya clasificado (cada reseña, `per_review` tokens)."""
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM llm_usage LIMIT 1").fetchone():
                return 0
            per_minute: dict[float, int] = {}
            for (analyzed_at,) in conn.execute("SELECT analyzed_at FROM analyses"):
                at = datetime.fromisoformat(analyzed_at).timestamp()
                if at > since:
                    per_minute[at - at % 60] = per_minute.get(at - at % 60, 0) + 1
            rows = [(at, n * per_review, n) for at, n in sorted(per_minute.items())]
            conn.executemany("INSERT INTO llm_usage (at, tokens, reviews) VALUES (?, ?, ?)", rows)
        return len(rows)

    def problem_rows(self, version: str, lead_ids: Optional[Iterable[str]] = None) -> list[dict]:
        """Cada problema detectado, con su reseña, su negocio y su cita."""
        with self._conn() as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT p.id, p.review_id, p.theme, p.label, p.gravity, p.quote,
                          r.lead_id, r.stars, r.published_at, b.name AS business, b.sector
                   FROM problems p JOIN analyses a ON a.review_id = p.review_id AND a.version = ?
                   JOIN reviews r ON r.review_id = p.review_id JOIN businesses b ON b.lead_id = r.lead_id""", (version,))]
        if lead_ids is not None:
            wanted = set(lead_ids)
            rows = [r for r in rows if r["lead_id"] in wanted]
        return rows

    def pain_signals(self, lead_ids: Iterable[str], version: Optional[str] = None) -> dict[str, dict]:
        """Por negocio, lo que dicen sus reseñas negativas leídas (para el puntaje de prospección): cuántas se
        analizaron, cuántas tienen un dolor que se resuelve con tecnología, cuántas hablan de información mal
        cargada (horarios, abierto/cerrado, dirección) y a cuántas respondió el dueño."""
        from gmaps_scraper.deep.taxonomy import PROMPT_VERSION, SOLVABLE_THEMES, THEME_BY_CODE
        from gmaps_scraper.pipeline.prospect_score import is_info_label

        ids = list(dict.fromkeys(lead_ids))
        reviews: dict[str, dict[str, dict]] = {}
        with self._conn() as conn:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                for r in conn.execute(
                        f"""SELECT r.lead_id, r.review_id, r.owner_replied, p.theme, p.label
                            FROM analyses a JOIN reviews r ON r.review_id = a.review_id
                            LEFT JOIN problems p ON p.review_id = a.review_id
                            WHERE a.version = ? AND r.lead_id IN ({', '.join('?' for _ in chunk)})""",
                        [version or PROMPT_VERSION, *chunk]):
                    review = reviews.setdefault(r["lead_id"], {}).setdefault(
                        r["review_id"], {"replied": bool(r["owner_replied"]), "solvable": False, "info": False})
                    if r["theme"] is not None:
                        theme = THEME_BY_CODE.get(r["theme"])
                        review["solvable"] |= bool(theme and theme.key in SOLVABLE_THEMES)
                        review["info"] |= is_info_label(r["label"])
        return {lead_id: {"analyzed": len(rs), "solvable": sum(r["solvable"] for r in rs.values()),
                          "info": sum(r["info"] for r in rs.values()), "replied": sum(r["replied"] for r in rs.values())}
                for lead_id, rs in reviews.items()}

    # ------------------------------------------------------------------ unificación de etiquetas

    def label_groups(self, sector: str) -> dict[tuple[int, str], str]:
        with self._conn() as conn:
            return {(r["theme"], r["label"]): r["canonical"] for r in conn.execute(
                "SELECT theme, label, canonical FROM label_groups WHERE sector = ?", (sector,))}

    def save_label_groups(self, sector: str, mapping: dict[tuple[int, str], str]) -> None:
        with self._conn() as conn:
            conn.executemany(
                """INSERT INTO label_groups (sector, theme, label, canonical) VALUES (?, ?, ?, ?)
                   ON CONFLICT(sector, theme, label) DO UPDATE SET canonical = excluded.canonical""",
                [(sector, theme, label, canonical) for (theme, label), canonical in mapping.items()])

    # ------------------------------------------------------------------ corridas

    def create_run(self, params: dict) -> int:
        with self._conn() as conn:
            cur = conn.execute("INSERT INTO runs (created_at, params) VALUES (?, ?)",
                               (_now(), json.dumps(params, ensure_ascii=False)))
            return int(cur.lastrowid)

    def update_run(self, run_id: int, **fields: Any) -> None:
        if not fields:
            return
        values = [json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v for k, v in fields.items()]
        with self._conn() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", [*values, run_id])

    def finish_run(self, run_id: int, status: str, **fields: Any) -> None:
        self.update_run(run_id, status=status, finished_at=_now(), **fields)

    @staticmethod
    def _run_dict(row: sqlite3.Row) -> dict:
        d = dict(row)
        for f in JSON_FIELDS:
            d[f] = json.loads(d[f]) if d.get(f) else None
        return d

    def get_run(self, run_id: int) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return self._run_dict(row) if row else None

    def list_runs(self, limit: int = 50) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = [self._run_dict(r) for r in rows]
        for r in out:
            r.pop("report", None)  # el informe completo se pide por separado
        return out

    def mark_stale_runs(self) -> None:
        """Cierra corridas que quedaron "en curso" de un apagado anterior."""
        with self._conn() as conn:
            conn.execute("UPDATE runs SET status = 'stopped', finished_at = ? WHERE status = 'running'", (_now(),))

    def stats(self) -> dict:
        with self._conn() as conn:
            one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
            return {"businesses": one("SELECT COUNT(*) FROM businesses"), "reviews": one("SELECT COUNT(*) FROM reviews"),
                    "analyzed": one("SELECT COUNT(*) FROM analyses"), "problems": one("SELECT COUNT(*) FROM problems")}
