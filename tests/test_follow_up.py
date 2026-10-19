"""v1.1: prioridad, tags y fecha de recontacto; avisos de seguimiento (48 h sin novedades / fecha agendada)."""
from datetime import datetime, timedelta, timezone

import pytest

from gmaps_scraper.models import LeadRecord, WebsiteType
from gmaps_scraper.pipeline.follow_up import clean_date, clean_tags, follow_up
from gmaps_scraper.storage.database import LeadDatabase, leads_to_bytes

NOW = datetime(2026, 10, 19, 15, 0, tzinfo=timezone.utc)


def ago(hours: float) -> str:
    return (NOW - timedelta(hours=hours)).isoformat()


def local_day(days: int) -> str:
    """Un día relativo a hoy, en la zona horaria local (como lo elige el calendario)."""
    return (NOW.astimezone().date() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------- regla


def test_more_than_48_hours_without_a_note_asks_for_follow_up():
    assert follow_up("contactado", ago(100), ago(49), None, NOW)["kind"] == "stale"
    assert follow_up("contactado", ago(100), ago(47), None, NOW) is None
    stale = follow_up("pendiente", None, ago(72), None, NOW)
    assert stale == {"kind": "stale", "since": ago(72), "hours": 72}


def test_moving_the_card_also_counts_as_news_but_a_pending_card_without_notes_does_not_alert():
    assert follow_up("contactado", ago(10), ago(200), None, NOW) is None, "lo moviste hace 10 h"
    assert follow_up("propuesta", ago(60), None, None, NOW)["kind"] == "stale"
    assert follow_up("pendiente", None, None, None, NOW) is None


def test_closed_cards_never_alert():
    for status in ("cerrado", "rechazado", "freezado"):
        assert follow_up(status, ago(500), ago(500), local_day(-3), NOW) is None


def test_scheduled_date_alerts_that_day_and_silences_the_48_hours_before():
    assert follow_up("contactado", ago(200), ago(200), local_day(2), NOW) is None, "agendado a futuro: no molesta"
    assert follow_up("contactado", ago(200), ago(200), local_day(0), NOW) == {"kind": "due", "date": local_day(0), "days_late": 0}
    assert follow_up("contactado", ago(200), ago(200), local_day(-3), NOW)["days_late"] == 3


def test_a_note_written_on_or_after_the_scheduled_day_counts_as_contacted():
    # anotó algo hoy, y la fecha era hoy: ya está, sin aviso (y la nota es reciente)
    assert follow_up("contactado", ago(200), ago(1), local_day(0), NOW) is None
    # la fecha pasó hace 5 días, anotó ese mismo día y desde entonces nada: vuelve el aviso de 48 h
    five_days = (NOW - timedelta(days=5)).astimezone().replace(hour=12).astimezone(timezone.utc).isoformat()
    assert follow_up("contactado", ago(200), five_days, local_day(-5), NOW)["kind"] == "stale"


def test_clean_tags_and_dates():
    assert clean_tags(["  web ", "Web", "turnos   online", ""]) == ["web", "turnos online"]
    with pytest.raises(ValueError):
        clean_tags([f"t{i}" for i in range(9)])
    assert clean_date("2026-10-23") == "2026-10-23" and clean_date("") is None
    with pytest.raises(ValueError):
        clean_date("23/10/2026")


# ---------------------------------------------------------------------------- base


def lead(lead_id="a", name="Ferretería Sur") -> LeadRecord:
    return LeadRecord(id=lead_id, name=name, query_category="ferreterías", website_type=WebsiteType.NONE, reviews_count=120)


def test_priority_tags_and_next_contact_are_saved_and_partial_updates_keep_the_rest(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(lead())
        p = db.get_prospect("a")
        assert (p["priority"], p["tags"], p["next_contact"], p["follow_up"]) == (None, [], None, None)
        assert db.set_meta("a", priority="alta", tags=["web", "WEB", " turnos "], next_contact="2026-10-23")
        assert db.set_meta("a", priority="media")  # el resto queda igual
        p = db.get_prospect("a")
        assert (p["priority"], p["tags"], p["next_contact"]) == ("media", ["web", "turnos"], "2026-10-23")
        db.set_meta("a", priority="", tags=[], next_contact="")
        p = db.get_prospect("a")
        assert (p["priority"], p["tags"], p["next_contact"]) == (None, [], None)
        assert not db.set_meta("no-existe", priority="alta")
        with pytest.raises(ValueError):
            db.set_meta("a", priority="urgentisima")


def test_follow_ups_list_only_the_ones_that_need_attention(tmp_path):
    later = [NOW]
    with LeadDatabase(tmp_path / "leads.db", clock=lambda: later[0]) as db:
        for i, name in enumerate(("Llamado hace rato", "Agendado hoy", "Al día", "Cerrado")):
            db.upsert(lead(str(i), name))
        db.add_note("0", "Le pasé precios")
        db.add_note("2", "Quedamos en hablar la semana que viene")
        db.set_meta("2", next_contact=(datetime.now().date() + timedelta(days=7)).isoformat())
        db.set_meta("1", next_contact=datetime.now().date().isoformat())
        db.add_note("3", "Firmó")
        db.update_prospect("3", status="cerrado")
        later[0] = datetime.now(timezone.utc) + timedelta(hours=50)  # dos días después
        follow_ups = {f["name"]: f["follow_up"] for f in db.follow_ups()}
    assert set(follow_ups) == {"Llamado hace rato", "Agendado hoy"}, "el agendado a futuro y el cerrado no avisan"
    assert follow_ups["Llamado hace rato"]["kind"] == "stale" and follow_ups["Llamado hace rato"]["hours"] >= 48
    today = datetime.now().date()
    late = (later[0].astimezone().date() - today).days  # 2 o 3, según la hora a la que corra el test
    assert follow_ups["Agendado hoy"] == {"kind": "due", "date": today.isoformat(), "days_late": late}


def test_removing_a_prospect_also_removes_its_meta(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(lead())
        db.set_meta("a", priority="alta", tags=["web"])
        db.delete_leads(["a"])
        assert db.conn.execute("SELECT COUNT(*) FROM prospect_meta").fetchone()[0] == 0
        db.upsert(lead())
        assert db.get_prospect("a")["priority"] is None, "si se guarda de nuevo, arranca de cero"


def test_export_has_priority_tags_and_next_contact(tmp_path):
    import io

    import pandas as pd

    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(lead())
        db.set_meta("a", priority="alta", tags=["web", "turnos"], next_contact="2026-10-23")
        rows = db.query_leads()
    df = pd.read_csv(io.BytesIO(leads_to_bytes(rows, "csv")))
    assert df.loc[0, "priority"] == "alta" and df.loc[0, "tags"] == "web, turnos" and df.loc[0, "next_contact"] == "2026-10-23"


def test_changing_only_meta_or_notes_does_not_restart_the_time_in_the_column(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(lead())
        db.update_prospect("a", note="Primera charla")
        db.set_meta("a", next_contact="2026-10-23")
        assert db.get_prospect("a")["status_updated_at"] is None, "sigue pendiente desde que se guardó"
        db.update_prospect("a", status="contactado")
        since = db.get_prospect("a")["status_updated_at"]
        db.update_prospect("a", note="Le mandé precios")
        assert db.get_prospect("a")["status_updated_at"] == since
