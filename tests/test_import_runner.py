"""run_import: corre el comando de 'agregar un prospecto puntual' y espera a que termine."""
import asyncio
import sys
from pathlib import Path

import pytest

from gmaps_scraper.api.import_runner import PlaceImportError, default_import_command, run_import
from gmaps_scraper.storage.database import LeadDatabase

FAKE = Path(__file__).parent / "fake_import.py"


def cmd(db_path, *extra):
    return [sys.executable, str(FAKE), "https://maps.app.goo.gl/x", "--db", str(db_path), *extra]


def test_run_import_returns_the_saved_lead(tmp_path):
    db_path = tmp_path / "leads.db"
    result = asyncio.run(run_import(cmd(db_path)))
    assert result == {"id": "import-1", "name": "Estudio Pérez y Asociados", "existed": False}
    with LeadDatabase(db_path) as db:
        assert db.get_prospect("import-1")["name"] == "Estudio Pérez y Asociados"

    # un segundo link al mismo negocio: existed pasa a True y no se pisa su historial
    with LeadDatabase(db_path) as db:
        db.update_prospect("import-1", status="contactado")
    result2 = asyncio.run(run_import(cmd(db_path)))
    assert result2["existed"] is True
    with LeadDatabase(db_path) as db:
        assert db.get_prospect("import-1")["status"] == "contactado"


def test_run_import_raises_with_the_process_own_message_when_it_fails(tmp_path):
    with pytest.raises(PlaceImportError, match="Probá pegando el link"):
        asyncio.run(run_import(cmd(tmp_path / "leads.db", "--fail")))


def test_run_import_times_out_and_kills_the_process(tmp_path):
    with pytest.raises(PlaceImportError, match="Tardó demasiado"):
        asyncio.run(run_import(cmd(tmp_path / "leads.db", "--slow", "5"), timeout_s=0.2))


def test_default_import_command_passes_the_url_and_the_db():
    cmd_ = default_import_command("https://maps.app.goo.gl/x", Path("/tmp/leads.db"))
    assert cmd_[-3:] == ["https://maps.app.goo.gl/x", "--db", str(Path("/tmp/leads.db"))]
    assert "import-url" in cmd_
