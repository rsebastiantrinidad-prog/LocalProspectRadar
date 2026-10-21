"""Importador falso para probar la API sin abrir Google Maps.

Imita a `gmaps_scraper.main import-url`: guarda de verdad el negocio en la base (con `add_manual`, el
mismo método real) e imprime la misma línea final "RESULTADO {...}". Opciones de prueba:
  --fail   no llega a leer la ficha (como un link roto): sale con error y sin esa línea
  --slow   duerme esa cantidad de segundos antes de terminar (para probar el timeout)
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gmaps_scraper.models import LeadRecord, WebsiteType  # noqa: E402
from gmaps_scraper.storage.database import LeadDatabase  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--db", required=True)
    ap.add_argument("--fail", action="store_true")
    ap.add_argument("--slow", type=float, default=0)
    ap.add_argument("--list-id", type=int, default=None)
    args = ap.parse_args()

    if args.slow:
        time.sleep(args.slow)
    if args.fail:
        print("No se pudo leer esa ficha de Maps. Probá pegando el link que copia 'Compartir' desde la ficha.",
              file=sys.stderr, flush=True)
        return 1

    lead = LeadRecord(
        id="import-1", name="Estudio Pérez y Asociados", query_category="agregado a mano",
        website_type=WebsiteType.NONE, reviews_count=12, rating=4.6, maps_url=args.url,
    )
    with LeadDatabase(args.db) as db:
        existed = db.add_manual(lead, "Agregado a mano desde un link de Maps", args.list_id)
    print("RESULTADO " + json.dumps({"id": lead.id, "name": lead.name, "existed": existed}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
