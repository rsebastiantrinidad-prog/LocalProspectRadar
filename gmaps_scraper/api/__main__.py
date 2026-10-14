"""Levanta la API:  python -m gmaps_scraper.api  [--port 8000] [--db data/leads.db]"""
from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from gmaps_scraper.api.app import create_app
from gmaps_scraper.config import DEFAULT_DB_PATH


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Prospect Radar · API")
    parser.add_argument("--host", default="127.0.0.1", help="Por defecto solo local (127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH,
                        help="Base de búsquedas y prospectos; la del análisis profundo (deep.db) va al lado.")
    args = parser.parse_args()
    uvicorn.run(create_app(db_path=args.db), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
