"""Scraper falso para probar la API sin abrir Google Maps.

Imita a `gmaps_scraper.main scrape`: mismo formato de log, mismos registros en la base y el mismo
protocolo de detención (archivo --stop-file). Opciones de prueba:
  --ignore-stop  no respeta la detención ordenada (para probar el corte forzado)
  --crash        termina con error sin cerrar la búsqueda en la base
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gmaps_scraper.models import LeadRecord, Reputation, SampleReview, WebsiteType  # noqa: E402
from gmaps_scraper.storage.database import LeadDatabase  # noqa: E402


def log(msg: str, level: str = "INFO", name: str = "gmaps_scraper") -> None:
    print(f"{time.strftime('%H:%M:%S')} {level:<7} {name}: {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--run-id", type=int, required=True)
    ap.add_argument("--stop-file", required=True)
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--delay", type=float, default=0.1)
    ap.add_argument("--ignore-stop", action="store_true")
    ap.add_argument("--crash", action="store_true")
    ap.add_argument("--no-reputation", dest="reputation", action="store_false")
    args = ap.parse_args()

    ext = "gmaps_scraper.core.extractor"
    stop = Path(args.stop_file)
    log("Log detallado en logs/scraper.log")
    db = LeadDatabase(args.db)
    log(f"Búsqueda #{args.run_id} creada · zona: Zona de prueba")
    log("Filtro de zona: 2.00 km alrededor de -31.000000, -64.000000")
    log("1 rubro(s) × 1 punto(s) = 1 búsqueda(s): peluquerias")
    log("[1/1] peluquerias · https://www.google.com/maps/search/peluquerias")
    log("2 negocios fuera de la zona descartados", name=ext)
    log(f"{args.n} tarjetas nuevas para procesar", name=ext)

    if args.crash:
        log("Error fatal durante el scraping", level="ERROR")
        return 1

    status, saved = "done", 0
    for i in range(1, args.n + 1):
        if stop.exists() and not args.ignore_stop:
            log(f"Búsqueda detenida por el usuario: se conservan {saved} resultados")
            status = "stopped"
            break
        log(f"Abriendo ficha {i}/{args.n}: Negocio {i}", name=ext)
        time.sleep(args.delay)
        lead = LeadRecord(
            id=f"fake-{i}", name=f"Negocio {i}", query_category="peluquerias",
            website_type=WebsiteType.NONE if i % 2 else WebsiteType.CUSTOM_DOMAIN,
            lead_score=100 - i, reviews_count=10 * i, latitude=-31.0 + i / 1000, longitude=-64.0,
            phone=f"351000{i:04d}", address=f"Calle {i}",
            maps_url=f"https://www.google.com/maps/place/Negocio+{i}/data=!4m7!3m6!1s0x9432a28b{i:08x}:0xd7d9ce46{i:08x}!8m2",
        )
        if args.reputation:
            db.save_reputation(lead.id, Reputation(
                stars={1: 10 * i, 2: i, 3: 2, 4: 5, 5: 60 - 5 * i},
                topics=[("teléfono", 3 * i), ("recepcionista", 2)],
                reviews=[
                    SampleReview(stars=1, date="Hace 2 meses", text="Nunca atienden el teléfono.", owner_replied=False),
                    SampleReview(stars=5, date="Hace 1 año", text="Excelente atención.", owner_replied=True),
                ],
            ))
        db.add_result(args.run_id, lead, distance_km=round(0.1 * i, 3))
        log(f"  + {lead.name:<40} score={lead.lead_score:3d} web={lead.website_type.value:<13} "
            f"reseñas={lead.reviews_count}")
        saved += 1

    log(f"Rubro 'peluquerias': {saved} leads nuevos")
    if not args.ignore_stop:
        db.finish_run(args.run_id, status)
    log(f"Resumen: búsqueda #{args.run_id}, {saved} resultados, 0 duplicados")
    print(f"Listo: búsqueda #{args.run_id} con {saved} resultados para revisar "
          "(no se guardaron en Mis prospectos), 0 duplicados descartados.", flush=True)
    while args.ignore_stop:  # simula un proceso colgado que no cierra solo
        time.sleep(0.2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
