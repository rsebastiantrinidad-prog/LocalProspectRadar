"""CLI: scrapear Google Maps, exportar leads calificados y ver estadísticas."""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Optional

import typer

from gmaps_scraper.config import DEFAULT_CATEGORIES, DEFAULT_DB_PATH, DEFAULT_ZOOM, GRID_STEP_KM, MAX_FEED_RESULTS
from gmaps_scraper.core.grid import (
    GeoPoint,
    build_search_url,
    grid_from_bbox,
    grid_from_center,
    haversine_km,
    parse_coordinate,
)
from gmaps_scraper.logging_setup import setup_logging
from gmaps_scraper.models import LeadRecord
from gmaps_scraper.pipeline.classifier import classify_website
from gmaps_scraper.pipeline.deduplicator import Deduplicator, make_lead_id
from gmaps_scraper.pipeline.scoring import calculate_score
from gmaps_scraper.storage.database import LeadDatabase, export_leads
from gmaps_scraper.zone import RatingRange, ReviewRange, describe_zone, normalize_categories, run_params

app = typer.Typer(add_completion=False, help="Motor de generación de leads desde Google Maps.")
log = logging.getLogger("gmaps_scraper")


def _parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = [float(p) for p in value.split(",")]
    if len(parts) != 4:
        raise typer.BadParameter("--bbox espera 'min_lat,max_lat,min_lon,max_lon'")
    return parts[0], parts[1], parts[2], parts[3]


_normalize_categories = normalize_categories  # alias histórico (lo usan los tests)


def build_lead(raw, query_category: str) -> LeadRecord:
    lead = LeadRecord(
        id=make_lead_id(raw.name, raw.phone, raw.latitude, raw.longitude),
        name=raw.name,
        query_category=query_category,
        detected_category=raw.detected_category,
        address=raw.address,
        phone=raw.phone,
        raw_website=raw.raw_website,
        website_type=classify_website(raw.raw_website),
        rating=raw.rating,
        reviews_count=raw.reviews_count,
        price_level=raw.price_level,
        is_claimed=raw.is_claimed,
        latitude=raw.latitude,
        longitude=raw.longitude,
        maps_url=raw.maps_url,
        maps_profile=getattr(raw, "maps_profile", None),
    )
    lead.lead_score = calculate_score(lead)
    return lead


@app.command()
def scrape(
    categories: Optional[list[str]] = typer.Option(
        None, "--category", "-c",
        help="Rubro a buscar. Repetible (-c peluquerias -c barberias) o separado por comas. "
             "Si se omite, recorre la lista DEFAULT_CATEGORIES de config.py.",
    ),
    location: Optional[str] = typer.Option(None, "--location", "-l", help="Zona en texto, ej. 'Palermo, Buenos Aires'."),
    coord: Optional[str] = typer.Option(
        None, "--coord", help="Centro pegado desde Google Maps: '-31.4201, -64.1888', un link de Maps o grados/min/seg."
    ),
    lat: Optional[float] = typer.Option(None, help="Latitud del centro (alternativa a --location)."),
    lon: Optional[float] = typer.Option(None, help="Longitud del centro."),
    radius_km: float = typer.Option(0.0, "--radius-km", "-r", help="Radio para grid search. 0 = una sola búsqueda."),
    bbox: Optional[str] = typer.Option(None, help="Bounding box 'min_lat,max_lat,min_lon,max_lon'."),
    step_km: float = typer.Option(GRID_STEP_KM, help="Separación entre puntos de la grilla (km)."),
    zoom: int = typer.Option(DEFAULT_ZOOM, help="Zoom de Maps para cada punto de la grilla."),
    limit: int = typer.Option(50, help="Máximo de resultados por búsqueda. 0 = sin límite."),
    min_reviews: int = typer.Option(0, "--min-reviews", min=0, help="Solo negocios con al menos estas reseñas en Google."),
    max_reviews: int = typer.Option(0, "--max-reviews", min=0, help="Solo negocios con hasta estas reseñas. 0 = sin tope."),
    min_rating: float = typer.Option(0, "--min-rating", min=0, max=5, help="Solo negocios con al menos estas estrellas (ej. 3.5). 0 = sin mínimo."),
    max_rating: float = typer.Option(0, "--max-rating", min=0, max=5, help="Solo negocios con hasta estas estrellas (ej. 4.5). 0 = sin tope."),
    reputation: bool = typer.Option(
        True, "--reputation/--no-reputation",
        help="Leer de cada negocio el histograma de estrellas, los temas y las reseñas visibles (suma ~3-5 s por negocio).",
    ),
    save_all: bool = typer.Option(
        False, "--save-all", help="Además de registrar los resultados, guardarlos todos en Mis prospectos."
    ),
    save_list_id: Optional[int] = typer.Option(
        None, "--list-id", help="Con --save-all: en qué lista de Mis prospectos (por defecto, la primera)."
    ),
    headless: bool = typer.Option(True, "--headless/--show-browser", help="Ocultar o mostrar el navegador."),
    db_path: Path = typer.Option(DEFAULT_DB_PATH, "--db", help="Ruta de la base SQLite."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    run_id_arg: Optional[int] = typer.Option(
        None, "--run-id", hidden=True,
        help="Usa una búsqueda ya creada en la base (la API la crea antes de lanzar el proceso).",
    ),
    stop_file: Optional[Path] = typer.Option(
        None, "--stop-file", hidden=True,
        help="Si este archivo aparece, la búsqueda termina la ficha en curso y cierra conservando lo encontrado.",
    ),
) -> None:
    """Busca negocios en Google Maps y registra los resultados como una búsqueda del historial.

    Los resultados NO pasan a Mis prospectos salvo que se use --save-all; desde la interfaz se
    eligen cuáles guardar.
    """
    from gmaps_scraper.core.browser import launch_browser
    from gmaps_scraper.core.extractor import resolve_location, scrape_search, set_stop_check

    log_path = setup_logging(verbose)

    def stop_requested() -> bool:
        return stop_file is not None and stop_file.exists()

    set_stop_check(stop_requested)
    log.info("Log detallado en %s", log_path)
    if coord:
        try:
            center_point = parse_coordinate(coord)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--coord")
        lat, lon = center_point.lat, center_point.lon
    if (lat is None) != (lon is None):
        raise typer.BadParameter("--lat y --lon deben usarse juntos")
    if not (location or lat is not None or bbox):
        raise typer.BadParameter("Indicá --location, --coord, --lat/--lon o --bbox")

    if max_reviews and max_reviews < min_reviews:
        raise typer.BadParameter("El máximo de reseñas no puede ser menor que el mínimo", param_hint="--max-reviews")
    review_range = ReviewRange(min_reviews, max_reviews or None)
    if min_rating and max_rating and max_rating < min_rating:
        raise typer.BadParameter("El máximo de estrellas no puede ser menor que el mínimo", param_hint="--max-rating")
    rating_range = RatingRange(min_rating or None, max_rating or None)
    category_list = _normalize_categories(categories)
    remaining_total = limit if limit > 0 else float("inf")
    saved = skipped = 0
    run_id: Optional[int] = None
    run_status = "error"

    zone_label = describe_zone(location, lat, lon, radius_km, bbox)

    try:
        with LeadDatabase(db_path) as db, launch_browser(headless=headless) as page:
            if run_id_arg is not None:
                if db.get_run(run_id_arg) is None:
                    raise typer.BadParameter(f"No existe la búsqueda #{run_id_arg}", param_hint="--run-id")
                run_id = run_id_arg
            else:
                run_id = db.create_run(
                    category_list, zone_label,
                    run_params(limit=limit, radius_km=radius_km, step_km=step_km, zoom=zoom,
                               location=location, lat=lat, lon=lon, bbox=bbox,
                               min_reviews=min_reviews, max_reviews=max_reviews or None,
                               min_rating=min_rating or None, max_rating=max_rating or None),
                )
            # La deduplicación es solo dentro de esta búsqueda: lo que ya está en Mis prospectos
            # igual se muestra (marcado como guardado).
            dedup = Deduplicator()
            log.info("Búsqueda #%d creada · zona: %s", run_id, zone_label)

            # Armado de las búsquedas: grilla por bbox / centro+radio, o una búsqueda textual.
            # `in_area` descarta lo que Maps devuelve fuera de la zona pedida.
            in_area = None
            center: Optional[GeoPoint] = None
            if bbox:
                box = _parse_bbox(bbox)
                points: list[Optional[GeoPoint]] = list(grid_from_bbox(*box, step_km=step_km))
                in_area = lambda la, lo: box[0] <= la <= box[1] and box[2] <= lo <= box[3]  # noqa: E731
                if lat is not None:  # cuadrado centrado en una coordenada: sirve para medir distancias
                    center = GeoPoint(lat, lon)
                log.info("Filtro de zona: bounding box %s", bbox)
            elif lat is not None or radius_km > 0:
                center = GeoPoint(lat, lon) if lat is not None else resolve_location(page, location)
                if center is None:
                    raise typer.BadParameter(f"No se pudo geolocalizar '{location}'")
                points = list(grid_from_center(center.lat, center.lon, radius_km, step_km))
                if lat is None:  # geolocalizado desde el texto: se guarda para dibujar la zona
                    db.set_run_center(run_id, center.lat, center.lon)
                if radius_km > 0:
                    in_area = lambda la, lo: haversine_km(center, GeoPoint(la, lo)) <= radius_km  # noqa: E731
                    log.info("Filtro de zona: %.2f km alrededor de %.6f, %.6f", radius_km, center.lat, center.lon)
            else:
                points = [None]

            total_searches = len(category_list) * len(points)
            log.info(
                "%d rubro(s) × %d punto(s) = %d búsqueda(s): %s",
                len(category_list), len(points), total_searches, ", ".join(category_list),
            )

            search_no = 0
            for c_idx, category in enumerate(category_list):
                if saved >= remaining_total or stop_requested():
                    break
                # El cupo se reparte entre los rubros que faltan: lo que un rubro no usa pasa a los siguientes.
                quota = math.ceil((remaining_total - saved) / (len(category_list) - c_idx)) \
                    if limit > 0 else float("inf")
                saved_in_category = 0
                query = category if points[0] is not None else f"{category} en {location}"

                for point in points:
                    search_no += 1
                    if stop_requested():
                        break
                    if saved_in_category >= quota or saved >= remaining_total:
                        continue  # se sigue contando para que el progreso llegue al total
                    url = build_search_url(query, point, zoom)
                    log.info("[%d/%d] %s · %s", search_no, total_searches, category, url)
                    want = int(min(quota - saved_in_category, remaining_total - saved, MAX_FEED_RESULTS))
                    try:
                        accept = None
                        if review_range.active or rating_range.active:
                            def accept(card):
                                return review_range.accepts(card.reviews) and rating_range.accepts(card.rating)
                        for raw in scrape_search(page, url, want, dedup.has_place, in_area, with_reputation=reputation,
                                                 accept_card=accept):
                            if in_area and raw.latitude is not None and not in_area(raw.latitude, raw.longitude):
                                log.info("Fuera de la zona, descartado: %s", raw.name)
                                continue
                            if review_range.active and not review_range.contains(raw.reviews_count):
                                log.info("Fuera del rango de reseñas (%d), descartado: %s", raw.reviews_count, raw.name)
                                continue
                            if rating_range.active and not rating_range.contains(raw.rating):
                                log.info("Fuera del rango de estrellas (%s), descartado: %s", raw.rating, raw.name)
                                continue
                            lead = build_lead(raw, category)
                            record = lead.model_dump()
                            reason = dedup.duplicate_reason(record)
                            if reason:
                                skipped += 1
                                log.debug("Duplicado (%s): %s", reason, lead.name)
                                continue
                            dedup.add(record)
                            distance = (
                                round(haversine_km(center, GeoPoint(lead.latitude, lead.longitude)), 3)
                                if center is not None and lead.latitude is not None else None
                            )
                            if raw.reputation is not None:  # antes del resultado: así llega completo al cliente
                                db.save_reputation(lead.id, raw.reputation)
                            db.add_result(run_id, lead, distance)
                            if save_all:
                                db.upsert(lead, save_list_id)
                            saved += 1
                            saved_in_category += 1
                            neg = raw.reputation.negative_ratio if raw.reputation else None
                            log.info(
                                "  + %-40s score=%3d web=%-13s reseñas=%d%s",
                                lead.name[:40], lead.lead_score, lead.website_type.value, lead.reviews_count,
                                f" quejas={neg:.0%}" if neg is not None else "",
                            )
                            if saved_in_category >= quota or saved >= remaining_total or stop_requested():
                                break
                    except Exception as exc:  # una búsqueda que falla no debe cortar toda la corrida
                        log.error("Falló la búsqueda %s: %s", url, exc, exc_info=True)
                log.info("Rubro '%s': %d leads nuevos", category, saved_in_category)
            if stop_requested():
                run_status = "stopped"
                log.info("Búsqueda detenida por el usuario: se conservan %d resultados", saved)
            else:
                run_status = "done"
    except typer.BadParameter:
        raise
    except KeyboardInterrupt:
        run_status = "stopped"
        log.warning("Scraping interrumpido por el usuario")
    except Exception:
        log.exception("Error fatal durante el scraping")
        typer.echo(f"Error: {saved} resultados registrados antes de la falla. Ver {log_path}", err=True)
        raise typer.Exit(code=1)
    finally:
        if run_id is not None:
            with LeadDatabase(db_path) as db:
                db.finish_run(run_id, run_status)

    log.info("Resumen: búsqueda #%s, %d resultados, %d duplicados", run_id, saved, skipped)
    destino = "guardados en Mis prospectos" if save_all else "para revisar (no se guardaron en Mis prospectos)"
    typer.echo(f"Listo: búsqueda #{run_id} con {saved} resultados {destino}, {skipped} duplicados descartados.")


@app.command("import-url")
def import_url(
    url: str = typer.Argument(..., help="Link de la ficha de Maps del negocio (el que copia 'Compartir')."),
    reputation: bool = typer.Option(
        True, "--reputation/--no-reputation", help="Leer también su reputación (histograma, temas, reseñas visibles)."
    ),
    headless: bool = typer.Option(True, "--headless/--show-browser", help="Ocultar o mostrar el navegador."),
    db_path: Path = typer.Option(DEFAULT_DB_PATH, "--db", help="Ruta de la base SQLite."),
    list_id: Optional[int] = typer.Option(None, "--list-id", help="Lista de Mis prospectos (por defecto, la primera)."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Agrega un negocio puntual a Mis prospectos a partir del link de su ficha de Maps, sin pasar por una
    búsqueda: para el que identificás vos por fuera del radar (una recomendación, por ejemplo)."""
    from gmaps_scraper.core.browser import launch_browser
    from gmaps_scraper.core.extractor import import_single_place

    log_path = setup_logging(verbose)
    log.info("Log detallado en %s", log_path)
    with LeadDatabase(db_path) as db, launch_browser(headless=headless) as page:
        place = import_single_place(page, url, with_reputation=reputation)
        if place is None:
            log.error("No se pudo leer esa ficha de Maps: %s", url)
            typer.echo("No se pudo leer esa ficha de Maps. Probá pegando el link que copia 'Compartir' desde la ficha.", err=True)
            raise typer.Exit(code=1)
        lead = build_lead(place, "agregado a mano")
        existed = db.add_manual(lead, "Agregado a mano desde un link de Maps", list_id)
    log.info("%s: %s", "Actualizado" if existed else "Agregado", lead.name)
    # línea aparte para que la API la distinga del resto del log (no hay progreso que seguir: es un solo negocio)
    print("RESULTADO " + json.dumps({"id": lead.id, "name": lead.name, "existed": existed}, ensure_ascii=False), flush=True)


@app.command()
def export(
    output: Path = typer.Option(Path("leads.xlsx"), "--output", "-o", help="Archivo .xlsx o .csv."),
    min_score: int = typer.Option(0, help="Score mínimo."),
    no_website_only: bool = typer.Option(False, "--no-website-only", help="Excluir negocios con dominio propio."),
    category: Optional[str] = typer.Option(None, "--category", "-c", help="Filtrar por rubro buscado."),
    limit: Optional[int] = typer.Option(None, help="Máximo de filas."),
    db_path: Path = typer.Option(DEFAULT_DB_PATH, "--db", help="Ruta de la base SQLite."),
) -> None:
    """Exporta los leads filtrados a Excel o CSV, ordenados por score."""
    setup_logging()
    with LeadDatabase(db_path) as db:
        rows = db.query_leads(min_score=min_score, no_website_only=no_website_only, category=category, limit=limit)
    if not rows:
        typer.echo("No hay leads que cumplan los filtros.")
        raise typer.Exit(code=1)
    path = export_leads(rows, output)
    log.info("%d leads exportados a %s", len(rows), path)
    typer.echo(f"{len(rows)} leads exportados a {path}")


@app.command()
def rescore(db_path: Path = typer.Option(DEFAULT_DB_PATH, "--db", help="Ruta de la base SQLite.")) -> None:
    """Reclasifica la web y recalcula el score de todos los leads (útil tras cambiar las reglas)."""
    setup_logging()
    changed = 0
    with LeadDatabase(db_path) as db:
        rows = db.query_leads()
        for row in rows:
            lead = LeadRecord.model_validate(row)
            lead.website_type = classify_website(lead.raw_website)
            lead.lead_score = calculate_score(lead)
            if lead.website_type.value != row["website_type"] or lead.lead_score != row["lead_score"]:
                log.info("%s: %s/%s -> %s/%s", lead.name, row["website_type"], row["lead_score"],
                         lead.website_type.value, lead.lead_score)
                db.upsert(lead)
                changed += 1
    typer.echo(f"{changed} de {len(rows)} leads actualizados.")


@app.command()
def stats(db_path: Path = typer.Option(DEFAULT_DB_PATH, "--db", help="Ruta de la base SQLite.")) -> None:
    """Resumen de la base: totales por tipo de web y por rubro."""
    with LeadDatabase(db_path) as db:
        s = db.stats()
    typer.echo(f"Total: {s['total']}  |  Score promedio: {s['avg_score']}")
    typer.echo("Por tipo de web:")
    for k, v in s["by_type"].items():
        typer.echo(f"  {k:<15} {v}")
    typer.echo("Por rubro:")
    for k, v in s["by_category"].items():
        typer.echo(f"  {k:<25} {v}")


if __name__ == "__main__":
    app()
