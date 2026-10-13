"""Interfaz visual (Streamlit) para ScrappyDoo.

Ejecutar con:  streamlit run app.py

El scraping corre en un subproceso (la CLI) cuya salida se vuelca a logs/runs/; la UI la
lee en vivo para mostrar progreso. Así Playwright no comparte event loop con Streamlit y la
corrida sobrevive a los reruns de la página (cambiar filtros, etc.).
"""
from __future__ import annotations

import base64
import logging
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

from gmaps_scraper.config import BASE_DIR, DEFAULT_CATEGORIES, DEFAULT_DB_PATH, DEFAULT_ZOOM, GRID_STEP_KM, LOG_DIR
from gmaps_scraper.core.grid import GeoPoint, grid_from_bbox, grid_from_center, haversine_km, parse_coordinate
from gmaps_scraper.logging_setup import setup_logging
from gmaps_scraper.storage.database import LeadDatabase, leads_to_bytes

RUNS_DIR = LOG_DIR / "runs"
LINE_RE = re.compile(r"^(\d{2}:\d{2}:\d{2}) (\w+)\s+\S+: (.*)$")
SEARCH_RE = re.compile(r"^\[(\d+)/(\d+)\] (?:(.+?) · )?(\S+)$")
PLAN_RE = re.compile(r"^(\d+) rubro\(s\) × (\d+) punto\(s\) = (\d+) búsqueda")
RUN_RE = re.compile(r"^Búsqueda #(\d+) creada · zona: (.*)$")
LOADING_RE = re.compile(r"^Cargando resultados: (\d+) tarjetas")
OUTSIDE_RE = re.compile(r"^(\d+) negocios fuera de la zona descartados")
ZONE_RE = re.compile(r"^Filtro de zona: (.*)$")
CARDS_RE = re.compile(r"^(\d+) tarjetas nuevas para procesar")
CARD_RE = re.compile(r"^Abriendo ficha (\d+)/(\d+): (.*)$")
SAVED_RE = re.compile(r"\+ (.+?)\s+score=\s*(\d+)\s+web=(\S+)\s+reseñas=(\d+)")
CATEGORY_DONE_RE = re.compile(r"^Rubro '(.+)': (\d+) leads nuevos")
DONE_RE = re.compile(r"Listo: búsqueda #(\d+) con (\d+) resultados .*?, (\d+) duplicados")
PROBLEM_RE = re.compile(r"\b(WARNING|ERROR|CRITICAL)\b")
STALL_WARNING_S = 90  # sin salida nueva durante este tiempo se avisa de posible cuelgue
STOP_GRACE_S = 30  # tras pedir la detención, si el proceso no cerró solo en este tiempo se corta
WEBSITE_LABELS = {
    "none": "Sin web",
    "social_media": "Solo redes",
    "aggregator": "Agregador",
    "custom_domain": "Dominio propio",
}

ASSETS_DIR = BASE_DIR / "assets"
BRAND = {"navy": "#0A2A66", "orange": "#FF7A1A", "turquoise": "#22C7BE", "light": "#F4F6F8"}

st.set_page_config(page_title="Local Prospect Radar", page_icon=str(ASSETS_DIR / "favicon.png"), layout="wide")

# Detalles de marca que el tema de Streamlit no cubre.
st.markdown(
    f"""
    <style>
      .lpr-tagline {{
        font-family: Montserrat, sans-serif; font-size: .78rem; letter-spacing: .18em;
        text-transform: uppercase; color: {BRAND["navy"]}; opacity: .75; line-height: 1.7;
        text-align: right; padding-top: .8rem;
      }}
      .lpr-accent {{ width: 64px; height: 4px; border-radius: 4px; background: {BRAND["orange"]};
                     margin: .4rem 0 0 auto; }}
      [data-testid="stMetricValue"] {{ font-family: Montserrat, sans-serif; font-weight: 800; }}
      [data-testid="stTabs"] button p {{ font-weight: 600; }}
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def _ui_logger() -> logging.Logger:
    setup_logging(log_name="ui.log")
    return logging.getLogger("gmaps_scraper.ui")


log = _ui_logger()


# ---------------------------------------------------------------------------
# Gestión del subproceso de scraping
# ---------------------------------------------------------------------------

def _is_running() -> bool:
    proc = st.session_state.get("proc")
    return proc is not None and proc.poll() is None


def _kill_tree(pid: int) -> None:
    """Termina la CLI y los procesos hijos (driver de Playwright + Chromium)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        os.kill(pid, 15)


def _stop_scrape() -> None:
    """Pide una detención ordenada: la CLI termina la ficha en curso, guarda y cierra sola."""
    proc = st.session_state.get("proc")
    if proc is not None and proc.poll() is None and not st.session_state.get("stopped"):
        log.info("Detención pedida por el usuario (pid %s)", proc.pid)
        st.session_state.stop_file.touch()
        st.session_state.stopped = True
        st.session_state.stop_requested_at = time.time()


def _force_stop(proc) -> None:
    """Último recurso si la detención ordenada no responde."""
    log.warning("La búsqueda no cerró en %ds; se corta el proceso (pid %s)", STOP_GRACE_S, proc.pid)
    _kill_tree(proc.pid)
    proc.wait(timeout=10)
    with LeadDatabase(DEFAULT_DB_PATH) as db:
        db.mark_stale_runs(status="stopped")


def _start_scrape(args: list[str]) -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    run_log = RUNS_DIR / f"scrape_{datetime.now():%Y%m%d_%H%M%S}.log"
    stop_file = run_log.with_suffix(".stop")
    cmd = [sys.executable, "-m", "gmaps_scraper.main", "scrape", *args, "--stop-file", str(stop_file)]
    log.info("Iniciando scraping: %s", subprocess.list2cmdline(cmd))
    out = open(run_log, "w", encoding="utf-8")
    proc = subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        stdout=out,
        stderr=subprocess.STDOUT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    out.close()  # el hijo mantiene su propio handle
    st.session_state.update(proc=proc, run_log=run_log, stop_file=stop_file, stopped=False,
                            stop_requested_at=None, last_result=None, run_started=time.time())


def _parse_run(lines: list[str]) -> dict:
    """Traduce la salida de la CLI a un estado de progreso y a un registro de actividad legible."""
    state = {
        "saved": 0, "skipped": None, "problems": 0, "recent": [], "events": [],
        "search": (0, 0), "category": None, "cards": (0, 0), "loading": 0,
        "phase": "Iniciando…", "run_id": None,
    }

    def event(ts: str, icon: str, text: str) -> None:
        state["events"].append(f"`{ts}` {icon} {text}")

    for line in lines:
        m = LINE_RE.match(line)
        if not m:
            if done := DONE_RE.search(line):
                state["run_id"], state["saved"], state["skipped"] = (int(g) for g in done.groups())
            continue
        ts, level, msg = m.groups()

        if level in ("WARNING", "ERROR", "CRITICAL"):
            state["problems"] += 1
            event(ts, ":material/warning:", msg[:160])
        elif msg.startswith("Log detallado"):
            state["phase"] = "Abriendo el navegador…"
            event(ts, ":material/rocket_launch:", "Iniciando el navegador")
        elif g := RUN_RE.match(msg):
            state["phase"] = "Navegador listo"
            state["run_id"] = int(g.group(1))
            event(ts, ":material/check_circle:", f"Navegador listo · búsqueda #{g.group(1)} · {g.group(2)}")
        elif g := PLAN_RE.match(msg):
            event(ts, ":material/map:", f"Plan: {g.group(1)} rubro(s) × {g.group(2)} punto(s) = **{g.group(3)} búsquedas**")
        elif g := SEARCH_RE.match(msg):
            k, total = int(g.group(1)), int(g.group(2))
            state.update(search=(k, total), category=g.group(3), cards=(0, 0), loading=0)
            label = f"«{g.group(3)}»" if g.group(3) else "la zona"
            state["phase"] = f"Buscando {label} · búsqueda {k}/{total}"
            event(ts, ":material/travel_explore:", f"Búsqueda {k}/{total}: {label}")
        elif g := LOADING_RE.match(msg):
            state["loading"] = int(g.group(1))
            state["phase"] = f"Cargando resultados de {state['category'] or 'la búsqueda'}: {g.group(1)} negocios…"
        elif g := OUTSIDE_RE.match(msg):
            event(ts, ":material/wrong_location:", f"{g.group(1)} negocios fuera de la zona descartados")
        elif g := ZONE_RE.match(msg):
            event(ts, ":material/radar:", f"Solo se guardan negocios dentro de la zona ({g.group(1)})")
        elif g := CARDS_RE.match(msg):
            n = int(g.group(1))
            state["cards"] = (0, n)
            event(ts, ":material/storefront:", f"{n} negocios nuevos para revisar")
        elif g := CARD_RE.match(msg):
            i, n = int(g.group(1)), int(g.group(2))
            state["cards"] = (i, n)
            state["phase"] = f"Leyendo ficha {i}/{n}: {g.group(3)[:50]}"
        elif g := SAVED_RE.search(msg):
            state["saved"] += 1
            web = WEBSITE_LABELS.get(g.group(3), g.group(3))
            state["recent"].append(
                {"Negocio": g.group(1).strip(), "Score": int(g.group(2)), "Web": web, "Reseñas": int(g.group(4))}
            )
            event(ts, ":material/add_circle:", f"**{g.group(1).strip()}** · score {g.group(2)} · {web}")
        elif g := CATEGORY_DONE_RE.match(msg):
            event(ts, ":material/done_all:", f"Rubro «{g.group(1)}» terminado: {g.group(2)} leads")
        elif msg.startswith("Sin resultados"):
            event(ts, ":material/search_off:", "Sin resultados en esta búsqueda")
        elif msg.startswith("Resumen:"):
            state["phase"] = "Terminando…"
    return state


def _fmt_seconds(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}m {seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def _render_progress(state: dict, limit: int, ui: dict, elapsed: float, idle: float) -> None:
    k, total = state["search"]
    i, n = state["cards"]
    # Avance de búsquedas: las completas más la fracción de fichas leídas en la actual.
    if total:
        within = (i / n) if n else 0.0
        ui["search_bar"].progress(min((max(k - 1, 0) + within) / total, 1.0),
                                  text=f"Búsquedas: {max(k - 1, 0)} completas de {total}"
                                       + (f" · ficha {i}/{n} en curso" if n else ""))
    else:
        ui["search_bar"].progress(0.0, text="Búsquedas: preparando…")

    if limit > 0:
        ui["leads_bar"].progress(min(state["saved"] / limit, 1.0),
                                 text=f"Resultados encontrados: {state['saved']} de {limit}")
    else:
        ui["leads_bar"].progress(0.0, text=f"Resultados encontrados: {state['saved']} (sin límite)")

    m1, m2, m3, m4 = ui["metrics"]
    m1.metric("Resultados", state["saved"])
    m2.metric("Búsqueda", f"{k}/{total}" if total else "—")
    m3.metric("Tiempo", _fmt_seconds(elapsed))
    m4.metric("Avisos", state["problems"])

    if idle > STALL_WARNING_S:
        ui["heartbeat"].warning(
            f"Sin actividad hace {_fmt_seconds(idle)}. Puede estar esperando a Google Maps; "
            "si sigue así, detené la búsqueda y revisá la pestaña **Logs**.",
            icon=":material/hourglass_empty:",
        )
    else:
        ui["heartbeat"].caption(f":material/sync: Trabajando · última actividad hace {_fmt_seconds(idle)}")

    ui["events"].markdown("\n\n".join(reversed(state["events"][-10:])) or "…")
    if state["recent"]:
        ui["recent"].dataframe(pd.DataFrame(state["recent"][-8:][::-1]), hide_index=True, width="stretch")
    else:
        ui["recent"].caption("Los resultados van a aparecer acá.")


def _monitor_run(limit: int) -> None:
    """Sigue la corrida en curso (o la última) leyendo su archivo de salida."""
    proc = st.session_state.proc
    run_log: Path = st.session_state.run_log
    started = st.session_state.get("run_started", time.time())

    with st.status("Iniciando búsqueda…", expanded=True) as status:
        ui = {
            "search_bar": st.progress(0.0, text="Búsquedas: preparando…"),
            "leads_bar": st.progress(0.0, text="Resultados encontrados: 0"),
            "metrics": [col.empty() for col in st.columns(4)],
            "heartbeat": st.empty(),
        }
        feed_col, recent_col = st.columns([3, 2])
        # Alturas fijas: el panel no crece aunque la búsqueda dure mucho.
        with feed_col:
            st.markdown("**Actividad**")
            ui["events"] = st.container(height=320, border=False).empty()
        with recent_col:
            st.markdown("**Últimos resultados**")
            ui["recent"] = st.container(height=320, border=False).empty()
        with st.expander("Salida técnica", expanded=False):
            tail_box = st.empty()

        while True:
            finished = proc.poll() is not None
            lines = run_log.read_text(encoding="utf-8", errors="replace").splitlines() if run_log.exists() else []
            state = _parse_run(lines)
            now = time.time()
            idle = now - (run_log.stat().st_mtime if run_log.exists() else started)
            _render_progress(state, limit, ui, now - started, idle)
            stop_at = st.session_state.get("stop_requested_at")
            if stop_at and not finished:
                status.update(label=f"Deteniendo: terminando la ficha en curso y guardando "
                                    f"{state['saved']} resultados…", expanded=True)
                if now - stop_at > STOP_GRACE_S:
                    _force_stop(proc)
                    finished = True
            else:
                status.update(label=state["phase"], expanded=True)
            tail_box.code("\n".join(lines[-15:]) or "…", language=None)
            if finished:
                break
            time.sleep(0.7)

        rc = proc.returncode
        if stop_file := st.session_state.get("stop_file"):
            stop_file.unlink(missing_ok=True)
        run_id = state["run_id"]
        if run_id:
            st.session_state.selected_run = run_id
        if st.session_state.get("stopped"):
            result = ("warning", f"Búsqueda detenida: se conservaron **{state['saved']} resultados** "
                                 f"(búsqueda #{run_id}). Revisalos en la pestaña **Resultados** y elegí cuáles guardar.")
            log.info("Búsqueda #%s detenida con %d resultados", run_id, state["saved"])
        elif rc == 0:
            skipped = state["skipped"] or 0
            result = ("success", f"Listo: {state['saved']} resultados en la búsqueda #{run_id} "
                                 f"({skipped} duplicados descartados). Revisalos en la pestaña **Resultados** "
                                 "y elegí cuáles guardar.")
            log.info("Búsqueda #%s terminada OK: %d resultados", run_id, state["saved"])
        else:
            result = ("error", f"La búsqueda falló (código {rc}) tras encontrar {state['saved']} resultados. "
                               f"Detalle en la pestaña **Logs** → `runs/{run_log.name}`.")
            log.error("Scraping terminó con código %s. Salida: %s", rc, run_log)
        status.update(label=result[1], state="error" if result[0] == "error" else "complete")
    st.session_state.last_result = result
    st.session_state.proc = None
    st.session_state.last_limit = limit
    _export_bytes.clear()
    _results_bytes.clear()


# ---------------------------------------------------------------------------
# Datos
# ---------------------------------------------------------------------------

def _db_mtime() -> float:
    return DEFAULT_DB_PATH.stat().st_mtime if DEFAULT_DB_PATH.exists() else 0.0


def _load_leads(min_score: int, no_website_only: bool, category: str | None) -> list[dict]:
    with LeadDatabase(DEFAULT_DB_PATH) as db:
        return db.query_leads(min_score=min_score, no_website_only=no_website_only, category=category)


@st.cache_data(show_spinner=False)
def _export_bytes(min_score: int, no_website_only: bool, category: str | None, fmt: str, _mtime: float) -> bytes:
    return leads_to_bytes(_load_leads(min_score, no_website_only, category), fmt)


@st.cache_data(show_spinner=False)
def _results_bytes(run_id: int, ids: tuple[str, ...], fmt: str, _mtime: float) -> bytes:
    with LeadDatabase(DEFAULT_DB_PATH) as db:
        rows = [r for r in db.run_results(run_id) if r["id"] in set(ids)]
    for r in rows:
        r.pop("run_id", None)
        r.pop("saved", None)
    return leads_to_bytes(rows, fmt)


def _run_label(run: dict) -> str:
    started = datetime.fromisoformat(run["started_at"]).astimezone()
    cats = run["categories"]
    rubros = cats[0] if len(cats) == 1 else f"{len(cats)} rubros"
    estado = {"running": " · en curso", "stopped": " · detenida", "error": " · con error"}.get(run["status"], "")
    return (f"#{run['id']} · {started:%d/%m %H:%M} · {rubros} · {run['zone']} · "
            f"{run['results_count']} resultados{estado}")


LEAD_COLUMN_CONFIG = {
    "lead_score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d"),
    "name": "Negocio",
    "distance_km": st.column_config.NumberColumn("Distancia", format="%.2f km"),
    "phone": "Teléfono",
    "website_type": "Tipo de web",
    "raw_website": st.column_config.LinkColumn("Web declarada"),
    "reviews_count": "Reseñas",
    "rating": st.column_config.NumberColumn("Rating", format="%.1f ⭐"),
    "query_category": "Rubro buscado",
    "detected_category": "Categoría en Maps",
    "address": "Dirección",
    "is_claimed": "Ficha reclamada",
    "maps_url": st.column_config.LinkColumn("Maps", display_text="Abrir"),
}


# ---------------------------------------------------------------------------
# Mapas
# ---------------------------------------------------------------------------

def _pin_icon() -> dict:
    """Isotipo de la marca como marcador; la punta del pin (x=64, y=126) cae sobre la coordenada."""
    data = base64.b64encode((ASSETS_DIR / "pin.png").read_bytes()).decode()
    return {"url": f"data:image/png;base64,{data}", "width": 128, "height": 128, "anchorY": 126}


PIN_ICON = _pin_icon()
# Colores por tipo de web (paleta de marca): lo más vendible resalta más.
WEB_COLORS = {
    "none": [255, 122, 26],          # Naranja: sin web
    "social_media": [34, 199, 190],  # Turquesa: solo redes
    "aggregator": [10, 42, 102],     # Azul marino: agregador / subdominio de plataforma
    "custom_domain": [168, 176, 189],  # Gris: dominio propio
}
MAP_TOOLTIP = {
    "html": "<div style='font-family:Inter,sans-serif;font-size:12px;line-height:1.45;max-width:280px'>"
            "<b style='font-size:13px'>{name}</b><br/>{address}<br/>"
            "<span style='color:#FF7A1A;font-weight:600'>Score {lead_score}</span> · {web_label} · "
            "{reviews_count} reseñas<br/>{phone}{distance_label}</div>",
    "style": {"backgroundColor": "#FFFFFF", "color": "#0A2A66", "border": "1px solid #E3E8EF",
              "borderRadius": "8px", "boxShadow": "0 4px 14px rgba(10,42,102,.15)"},
}


def _fit_zoom(lat: float, span_km: float, height_px: int) -> float:
    """Zoom web-mercator para que `span_km` entre en `height_px` con margen."""
    meters_per_px = max(span_km, 0.4) * 1000 * 1.35 / height_px
    # deck.gl usa mosaicos de 512 px: a zoom 0 cada píxel mide 78.271,5 m en el ecuador.
    return max(3.0, min(17.0, math.log2(78_271.5 * math.cos(math.radians(lat)) / meters_per_px)))


def _zone_layers(zone: dict) -> list:
    """Zona buscada (un solo círculo o el rectángulo) y el pin en el centro."""
    layers = []
    c_lat, c_lon = zone["lat"], zone["lon"]
    if zone.get("bbox"):
        b = zone["bbox"]
        ring = [[b[2], b[0]], [b[3], b[0]], [b[3], b[1]], [b[2], b[1]]]
        layers.append(pdk.Layer(
            "PolygonLayer", [{"polygon": ring}], get_polygon="polygon", filled=True, stroked=True,
            get_fill_color=[34, 199, 190, 28], get_line_color=[34, 199, 190, 255], line_width_min_pixels=2,
        ))
    elif zone.get("radius_km", 0) > 0:
        layers.append(pdk.Layer(
            "ScatterplotLayer", pd.DataFrame([{"lat": c_lat, "lon": c_lon}]), get_position="[lon, lat]",
            get_radius=zone["radius_km"] * 1000, filled=True, stroked=True,
            get_fill_color=[34, 199, 190, 28], get_line_color=[34, 199, 190, 255], line_width_min_pixels=2,
        ))
    layers.append(pdk.Layer(
        "IconLayer", pd.DataFrame([{"lat": c_lat, "lon": c_lon, "icon": PIN_ICON}]),
        get_icon="icon", get_position="[lon, lat]", get_size=46,  # IconLayer usa píxeles por defecto
    ))
    return layers


def _zone_extent_km(zone: dict) -> float:
    if zone.get("bbox"):
        b = zone["bbox"]
        return max(haversine_km(GeoPoint(b[0], zone["lon"]), GeoPoint(b[1], zone["lon"])),
                   haversine_km(GeoPoint(zone["lat"], b[2]), GeoPoint(zone["lat"], b[3])))
    return 2 * max(zone.get("radius_km", 0), 0.3)


def _show_deck(layers: list, c_lat: float, c_lon: float, span_km: float, height: int, tooltip=None) -> None:
    st.pydeck_chart(
        pdk.Deck(
            layers=layers,
            initial_view_state=pdk.ViewState(latitude=c_lat, longitude=c_lon, zoom=_fit_zoom(c_lat, span_km, height)),
            map_provider="carto",
            map_style="light",
            tooltip=tooltip,
        ),
        height=height,
    )


def _render_zone_preview(lat, lon, radius_km: float, bbox, step_km: float, n_categories: int = 1) -> None:
    """Vista previa: la zona (un círculo o rectángulo) con el pin; los puntos internos, opcionales."""
    if bbox:
        zone = {"lat": (bbox[0] + bbox[1]) / 2, "lon": (bbox[2] + bbox[3]) / 2, "bbox": bbox}
        points = grid_from_bbox(*bbox, step_km=step_km)
    else:
        zone = {"lat": lat, "lon": lon, "radius_km": radius_km}
        points = grid_from_center(lat, lon, radius_km, step_km)

    layers = _zone_layers(zone)
    show_points = st.toggle("Ver puntos de búsqueda", key="show_grid_points",
                            help="Cada punto es una búsqueda en Maps; se reparten dentro de la zona.")
    if show_points and len(points) > 1:
        layers.insert(-1, pdk.Layer(
            "ScatterplotLayer", pd.DataFrame([{"lat": p.lat, "lon": p.lon} for p in points]),
            get_position="[lon, lat]", get_radius=1, radius_min_pixels=5, radius_max_pixels=5,
            get_fill_color=[255, 122, 26, 230], get_line_color=[255, 255, 255], stroked=True,
            line_width_min_pixels=1,
        ))
    _show_deck(layers, zone["lat"], zone["lon"], _zone_extent_km(zone), height=420)

    n = len(points)
    total = n * n_categories
    area = "rectángulo" if bbox else f"radio de {radius_km:g} km"
    rubros = f" × {n_categories} rubros = **{total} búsquedas**" if n_categories > 1 else ""
    st.caption(f":material/location_on: Centro {zone['lat']:.5f}, {zone['lon']:.5f} · {area} · "
               f"**{n} punto(s) de búsqueda**{rubros}. Solo se guardan negocios dentro de la zona.")
    if total > 80:
        st.warning(f"Son {total} búsquedas: puede tardar bastante. Subí la separación, achicá la zona "
                   "o elegí menos rubros. El límite de resultados corta antes si se alcanza.")


def _run_zone(run: dict) -> dict | None:
    """Zona de una búsqueda del historial, a partir de sus parámetros."""
    params = run.get("params") or {}
    if params.get("bbox"):
        b = tuple(float(v) for v in str(params["bbox"]).split(","))
        return {"lat": (b[0] + b[1]) / 2, "lon": (b[2] + b[3]) / 2, "bbox": b}
    if params.get("lat") is not None and params.get("lon") is not None:
        return {"lat": params["lat"], "lon": params["lon"], "radius_km": params.get("radius_km") or 0}
    return None


def _render_leads_map(rows: list[dict], zone: dict | None = None, height: int = 520) -> None:
    """Negocios coloreados por tipo de web, con tooltip, sobre la zona buscada (si la hay)."""
    pts = [r for r in rows if r.get("latitude") is not None and r.get("longitude") is not None]
    if not pts and zone is None:
        st.caption("Sin coordenadas para mostrar en el mapa.")
        return

    data = pd.DataFrame([{
        "lat": r["latitude"], "lon": r["longitude"],
        "name": r["name"], "address": r.get("address") or "Sin dirección",
        "lead_score": r["lead_score"], "reviews_count": r.get("reviews_count") or 0,
        "phone": r.get("phone") or "Sin teléfono",
        "web_label": WEBSITE_LABELS.get(r["website_type"], r["website_type"]),
        "distance_label": f" · a {r['distance_km']:.2f} km" if r.get("distance_km") is not None else "",
        "color": WEB_COLORS.get(r["website_type"], [120, 120, 120]),
    } for r in pts])

    layers = _zone_layers(zone) if zone else []
    if not data.empty:
        layers.append(pdk.Layer(
            "ScatterplotLayer", data, get_position="[lon, lat]", get_fill_color="color",
            get_radius=1, radius_min_pixels=8, radius_max_pixels=8, stroked=True, get_line_color=[255, 255, 255],
            line_width_min_pixels=2, pickable=True, auto_highlight=True,
            highlight_color=[10, 42, 102, 90],
        ))

    lats = list(data["lat"]) if not data.empty else []
    lons = list(data["lon"]) if not data.empty else []
    if zone:
        lats.append(zone["lat"])
        lons.append(zone["lon"])
    c_lat, c_lon = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2
    span = max(haversine_km(GeoPoint(min(lats), c_lon), GeoPoint(max(lats), c_lon)),
               haversine_km(GeoPoint(c_lat, min(lons)), GeoPoint(c_lat, max(lons))))
    if zone:
        span = max(span, _zone_extent_km(zone))
    _show_deck(layers, c_lat, c_lon, span, height=height, tooltip=MAP_TOOLTIP)

    counts = data["web_label"].value_counts().to_dict() if not data.empty else {}
    legend = " &nbsp;&nbsp; ".join(
        f"<span style='display:inline-block;width:11px;height:11px;border-radius:50%;"
        f"background:rgb({','.join(map(str, WEB_COLORS[k]))});border:2px solid #fff;"
        f"box-shadow:0 0 0 1px #d0d6e0;vertical-align:-1px'></span> {label} ({counts.get(label, 0)})"
        for k, label in WEBSITE_LABELS.items()
    )
    st.markdown(f"<div style='font-size:.85rem'>{legend} &nbsp;&nbsp; · &nbsp; Pasá el mouse sobre un punto "
                "para ver el detalle.</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

head_logo, head_tag = st.columns([3, 2], vertical_alignment="center")
head_logo.image(str(ASSETS_DIR / "logo.png"), width=300)
head_tag.markdown(
    '<div class="lpr-tagline">Negocios locales<br>más oportunidades<br>en el radar</div>'
    '<div class="lpr-accent"></div>',
    unsafe_allow_html=True,
)

running = _is_running()
tab_scrape, tab_results, tab_leads, tab_logs = st.tabs([
    ":material/travel_explore: Buscar prospectos",
    ":material/fact_check: Resultados",
    ":material/storefront: Mis prospectos",
    ":material/receipt_long: Logs",
])

# --- Scrapear --------------------------------------------------------------
with tab_scrape:
    monitor_area = st.container()
    mode = st.radio(
        "¿Cómo querés definir la zona?",
        ["Zona en texto", "Coordenadas + radio", "Bounding box"],
        horizontal=True,
        disabled=running,
    )
    selected_categories = st.multiselect(
        "Rubros",
        options=list(DEFAULT_CATEGORIES),
        placeholder="Todos los rubros comunes · o elegí / escribí los que quieras",
        accept_new_options=True,
        disabled=running,
        help="Vacío = recorre todos los rubros de la lista. Podés escribir un rubro que no esté y apretar Enter.",
    )
    search_categories = selected_categories or list(DEFAULT_CATEGORIES)
    if not selected_categories:
        st.caption(f"Se van a recorrer **{len(DEFAULT_CATEGORIES)} rubros**: {', '.join(DEFAULT_CATEGORIES)}.")

    location = lat = lon = bbox = None
    radius_km = 0.0
    zone_error = None
    if mode == "Zona en texto":
        c1, c2 = st.columns([3, 1])
        location = c1.text_input("Zona *", placeholder="Palermo, Buenos Aires", disabled=running)
        radius_km = c2.number_input("Radio (km)", 0.0, 50.0, 0.0, 0.5, disabled=running,
                                    help="0 = una sola búsqueda. Mayor a 0 = barrido en grilla alrededor de la zona.")
    elif mode == "Coordenadas + radio":
        c1, c2 = st.columns([3, 1])
        coord_text = c1.text_input(
            "Coordenada central *",
            placeholder="-31.4201, -64.1888",
            disabled=running,
            help="Pegala tal cual desde Google Maps (click derecho sobre el mapa → click en las coordenadas "
                 "para copiarlas). También acepta un link de Maps o grados/minutos/segundos.",
        )
        radius_km = c2.number_input("Radio (km)", 0.0, 50.0, 2.0, 0.5, disabled=running)
        if coord_text.strip():
            try:
                center = parse_coordinate(coord_text)
                lat, lon = center.lat, center.lon
            except ValueError as exc:
                zone_error = str(exc)
    else:
        c1, c2, c3, c4 = st.columns(4)
        bbox = (
            c1.number_input("Lat. mínima", -90.0, 90.0, -31.44, format="%.6f", disabled=running),
            c2.number_input("Lat. máxima", -90.0, 90.0, -31.40, format="%.6f", disabled=running),
            c3.number_input("Lon. mínima", -180.0, 180.0, -64.21, format="%.6f", disabled=running),
            c4.number_input("Lon. máxima", -180.0, 180.0, -64.16, format="%.6f", disabled=running),
        )
        if bbox[0] >= bbox[1] or bbox[2] >= bbox[3]:
            zone_error = "En el bounding box, los mínimos deben ser menores que los máximos."

    c1, c2 = st.columns(2)
    limit = c1.number_input("Máximo de resultados", 0, 5000, 50, 10, disabled=running,
                            help="Cuántos negocios traer como máximo en esta búsqueda. 0 = sin límite.")
    show_browser = c2.toggle("Mostrar el navegador", help="Útil para ver qué está haciendo o depurar.",
                             disabled=running)

    with st.expander("Opciones avanzadas"):
        a1, a2, a3 = st.columns(3)
        step_km = a1.number_input("Separación de la grilla (km)", 0.3, 5.0, GRID_STEP_KM, 0.1, disabled=running,
                                  help="Distancia entre puntos de búsqueda. Menor = más cobertura pero más lento.")
        zoom = a2.slider("Zoom de Maps", 12, 18, DEFAULT_ZOOM, disabled=running)
        verbose = a3.toggle("Log detallado (debug)", disabled=running)

    if zone_error:
        st.warning(zone_error)
    elif (lat is not None or bbox) and not running:
        _render_zone_preview(lat, lon, radius_km, bbox, step_km, len(search_categories))

    submitted = st.button("Buscar prospectos", type="primary", icon=":material/search:", disabled=running)

    if submitted:
        errors = []
        if mode == "Zona en texto" and not (location or "").strip():
            errors.append("Indicá la zona.")
        if mode == "Coordenadas + radio" and lat is None and not zone_error:
            errors.append("Indicá la coordenada central.")
        if zone_error:
            errors.append(zone_error)
        if errors:
            for e in errors:
                st.error(e)
        else:
            args = [a for c in search_categories for a in ("--category", c)]
            args += ["--limit", str(int(limit)),
                    "--step-km", str(step_km), "--zoom", str(zoom), "--radius-km", str(radius_km)]
            if location:
                args += ["--location", location.strip()]
            if lat is not None:
                args += ["--lat", str(lat), "--lon", str(lon)]
            if bbox:
                args += ["--bbox", ",".join(str(v) for v in bbox)]
            if show_browser:
                args.append("--show-browser")
            if verbose:
                args.append("--verbose")
            _start_scrape(args)
            st.session_state.last_limit = int(limit)
            running = True

    with monitor_area:  # arriba de todo, a la vista mientras corre
        if running:
            stopping = bool(st.session_state.get("stopped"))
            st.button("Deteniendo…" if stopping else "Detener búsqueda", icon=":material/stop_circle:",
                      on_click=_stop_scrape, disabled=stopping,
                      help="Termina la ficha en curso y conserva todo lo encontrado hasta ahora.")
        elif last := st.session_state.get("last_result"):
            getattr(st, last[0])(last[1])

# --- Resultados de búsqueda -------------------------------------------------
with tab_results:
    with LeadDatabase(DEFAULT_DB_PATH) as db:
        runs = db.list_runs()
    if not runs:
        st.info("Todavía no hiciste búsquedas. Arrancá una desde la pestaña **Buscar prospectos**.")
    else:
        runs_by_id = {r["id"]: r for r in runs}
        run_ids = list(runs_by_id)
        preferred = st.session_state.get("selected_run")
        run_id = st.selectbox(
            "Búsqueda", run_ids, index=run_ids.index(preferred) if preferred in runs_by_id else 0,
            format_func=lambda i: _run_label(runs_by_id[i]),
        )
        st.session_state.selected_run = run_id
        run = runs_by_id[run_id]
        st.caption(f"Rubros: {', '.join(run['categories'])}")
        if run["status"] == "running":
            st.info("Esta búsqueda está en curso: la tabla se completa cuando termina.", icon=":material/sync:")

        with LeadDatabase(DEFAULT_DB_PATH) as db:
            results = db.run_results(run_id)

        if not results:
            st.warning("Esta búsqueda no trajo resultados dentro de la zona pedida. Probá con un radio "
                       "más grande o con más rubros.")
        else:
            no_web = sum(r["website_type"] != "custom_domain" for r in results)
            already = sum(r["saved"] for r in results)
            r1, r2, r3, r4 = st.columns(4)
            r1.metric("Resultados", len(results))
            r2.metric("Sin dominio propio", no_web)
            r3.metric("Ya en Mis prospectos", already)
            r4.metric("Score promedio", round(sum(r["lead_score"] for r in results) / len(results), 1))

            f1, f2, f3 = st.columns([2, 2, 1])
            rmin = f1.slider("Score mínimo", 0, 100, 0, 5, key=f"rmin_{run_id}")
            cats = sorted({r["query_category"] for r in results})
            rcat = f2.selectbox("Rubro", ["Todos"] + cats, key=f"rcat_{run_id}") if len(cats) > 1 else "Todos"
            rnoweb = f3.toggle("Sin dominio propio", key=f"rnoweb_{run_id}")

            view = [
                r for r in results
                if r["lead_score"] >= rmin
                and (rcat == "Todos" or r["query_category"] == rcat)
                and (not rnoweb or r["website_type"] != "custom_domain")
            ]
            st.write(f"**{len(view)}** resultados con estos filtros. Marcá los que quieras guardar.")

            if view:
                df = pd.DataFrame(view).set_index("id")
                df["website_type"] = df["website_type"].map(WEBSITE_LABELS).fillna(df["website_type"])
                df["estado"] = df["saved"].map({True: "✓ Guardado", False: ""})
                select_all = st.toggle("Marcar todos los visibles", key=f"all_{run_id}")
                df.insert(0, "guardar", select_all & ~df["saved"])
                cols = ["guardar", "estado", "lead_score", "name", "distance_km", "phone", "website_type",
                        "raw_website", "reviews_count", "rating", "query_category", "detected_category",
                        "address", "maps_url"]
                if df["distance_km"].isna().all():
                    cols.remove("distance_km")
                edited = st.data_editor(
                    df[cols],
                    hide_index=True,
                    width="stretch",
                    height=min(38 + 35 * len(df), 460),
                    disabled=[c for c in cols if c != "guardar"],
                    column_config={
                        "guardar": st.column_config.CheckboxColumn("Guardar", help="Marcá para guardar en Mis prospectos"),
                        "estado": "Estado",
                        **LEAD_COLUMN_CONFIG,
                    },
                    key=f"editor_{run_id}_{select_all}_{rmin}_{rcat}_{rnoweb}",
                )
                to_save = [i for i in edited.index[edited["guardar"]] if not df.at[i, "saved"]]

                b1, b2, b3, _ = st.columns([2, 1, 1, 2])
                if b1.button(f"Guardar {len(to_save)} en Mis prospectos", type="primary",
                             icon=":material/bookmark_add:", disabled=not to_save):
                    with st.spinner("Guardando…"):
                        with LeadDatabase(DEFAULT_DB_PATH) as db:
                            n = db.save_results(run_id, to_save)
                    log.info("Guardados %d resultados de la búsqueda #%s", n, run_id)
                    _export_bytes.clear()
                    st.toast(f"{n} prospectos guardados", icon=":material/check_circle:")
                    st.rerun()

                visible_ids = tuple(df.index)
                mtime = _db_mtime()
                stamp = datetime.now().strftime("%Y%m%d_%H%M")
                b2.download_button("Excel", _results_bytes(run_id, visible_ids, "xlsx", mtime),
                                   file_name=f"busqueda_{run_id}_{stamp}.xlsx", icon=":material/download:",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                b3.download_button("CSV", _results_bytes(run_id, visible_ids, "csv", mtime),
                                   file_name=f"busqueda_{run_id}_{stamp}.csv", mime="text/csv",
                                   icon=":material/download:")

                st.markdown("**Mapa de resultados**")
                _render_leads_map(view, _run_zone(run))

        with st.popover("Eliminar esta búsqueda del historial", icon=":material/delete:",
                        disabled=run["status"] == "running"):
            st.write("Se borran los resultados de esta búsqueda. Lo que ya guardaste en **Mis prospectos** "
                     "no se toca.")
            if st.button("Sí, eliminar", type="primary", key=f"del_run_{run_id}"):
                with LeadDatabase(DEFAULT_DB_PATH) as db:
                    db.delete_run(run_id)
                log.info("Búsqueda #%s eliminada del historial", run_id)
                st.session_state.pop("selected_run", None)
                st.rerun()

# --- Mis prospectos ----------------------------------------------------------
with tab_leads:
    with st.spinner("Cargando prospectos…"):
        with LeadDatabase(DEFAULT_DB_PATH) as db:
            stats = db.stats()

    if stats["total"] == 0:
        st.info("Todavía no guardaste prospectos. Hacé una búsqueda y, en la pestaña **Resultados**, "
                "marcá los que te interesen y apretá **Guardar en Mis prospectos**.")
    else:
        by_type = stats["by_type"]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Prospectos guardados", stats["total"])
        m2.metric("Score promedio", stats["avg_score"])
        m3.metric("Sin web", by_type.get("none", 0))
        m4.metric("Solo redes / agregador", by_type.get("social_media", 0) + by_type.get("aggregator", 0))

        f1, f2, f3 = st.columns([2, 2, 1])
        min_score = f1.slider("Score mínimo", 0, 100, 0, 5)
        categories = ["Todos"] + list(stats["by_category"].keys())
        cat_choice = f2.selectbox("Rubro", categories)
        no_website_only = f3.toggle("Sin dominio propio")
        category_filter = None if cat_choice == "Todos" else cat_choice

        with st.spinner("Filtrando…"):
            rows = _load_leads(min_score, no_website_only, category_filter)

        st.write(f"**{len(rows)}** prospectos cumplen los filtros.")
        if rows:
            df = pd.DataFrame(rows).set_index("id")
            df["website_type"] = df["website_type"].map(WEBSITE_LABELS).fillna(df["website_type"])
            mark_all = st.toggle("Marcar todos los visibles", key="leads_mark_all")
            df.insert(0, "quitar", mark_all)
            cols = ["quitar", "lead_score", "name", "phone", "website_type", "raw_website", "reviews_count",
                    "rating", "query_category", "detected_category", "address", "is_claimed", "maps_url"]
            edited = st.data_editor(
                df[cols],
                hide_index=True,
                width="stretch",
                height=min(38 + 35 * len(df), 460),
                disabled=[c for c in cols if c != "quitar"],
                column_config={
                    "quitar": st.column_config.CheckboxColumn("Quitar", help="Marcá para quitar de Mis prospectos"),
                    **LEAD_COLUMN_CONFIG,
                },
                key=f"leads_editor_{min_score}_{cat_choice}_{no_website_only}_{stats['total']}_{mark_all}",
            )
            to_remove = list(edited.index[edited["quitar"]])

            d1, d2, d3, _ = st.columns([1, 1, 2, 2])
            with st.spinner("Preparando archivos…"):
                mtime = _db_mtime()
                xlsx = _export_bytes(min_score, no_website_only, category_filter, "xlsx", mtime)
                csv = _export_bytes(min_score, no_website_only, category_filter, "csv", mtime)
            stamp = datetime.now().strftime("%Y%m%d_%H%M")
            d1.download_button("Excel", xlsx, file_name=f"prospectos_{stamp}.xlsx", icon=":material/download:",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            d2.download_button("CSV", csv, file_name=f"prospectos_{stamp}.csv", mime="text/csv",
                               icon=":material/download:")
            with d3.popover(f"Quitar {len(to_remove)} seleccionados", icon=":material/bookmark_remove:",
                            disabled=not to_remove):
                st.write(f"Se van a quitar **{len(to_remove)}** prospectos de tu lista. Siguen disponibles "
                         "en el historial de búsquedas, desde donde los podés volver a guardar.")
                if st.button("Sí, quitar", type="primary"):
                    with LeadDatabase(DEFAULT_DB_PATH) as db:
                        db.delete_leads(to_remove)
                    log.info("Quitados %d prospectos", len(to_remove))
                    _export_bytes.clear()
                    st.session_state.pop("leads_mark_all", None)
                    st.rerun()

            with st.expander("Mapa de prospectos", expanded=True):
                _render_leads_map(rows)

# --- Logs ------------------------------------------------------------------
with tab_logs:
    log_files = sorted(
        [p for p in LOG_DIR.glob("*.log*")] + sorted(RUNS_DIR.glob("*.log"), reverse=True)[:20],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ) if LOG_DIR.exists() else []
    if not log_files:
        st.info("Todavía no hay archivos de log.")
    else:
        l1, l2, l3 = st.columns([3, 1, 1])
        chosen = l1.selectbox("Archivo", log_files, format_func=lambda p: str(p.relative_to(LOG_DIR)))
        n_lines = l2.number_input("Últimas líneas", 50, 5000, 300, 50)
        only_problems = l3.toggle("Solo errores y advertencias")
        st.button("Actualizar", icon=":material/refresh:")

        with st.spinner("Leyendo log…"):
            content = chosen.read_text(encoding="utf-8", errors="replace")
            lines = content.splitlines()
            if only_problems:
                # incluye las líneas de traceback que siguen a un ERROR
                filtered, in_trace = [], False
                for line in lines:
                    if PROBLEM_RE.search(line):
                        filtered.append(line)
                        in_trace = True
                    elif in_trace and not re.match(r"^\d{2}:\d{2}:\d{2}|^\d{4}-\d{2}-\d{2}", line):
                        filtered.append(line)
                    else:
                        in_trace = False
                lines = filtered
        st.caption(f"{chosen}  ·  {len(content.splitlines())} líneas en total")
        st.code("\n".join(lines[-int(n_lines):]) or "(vacío)", language=None)
        st.download_button("Descargar log completo", content, file_name=chosen.name, mime="text/plain",
                       icon=":material/download:")

# --- Seguimiento de la corrida (al final, para no bloquear el render de las otras pestañas) ---
if running:
    with monitor_area:
        _monitor_run(st.session_state.get("last_limit", 0))
    st.rerun()  # refresca la pestaña Resultados con la búsqueda recién terminada
