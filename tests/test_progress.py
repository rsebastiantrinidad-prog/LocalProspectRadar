from gmaps_scraper.progress import RunProgress

EXT = "gmaps_scraper.core.extractor"


def line(msg: str, level: str = "INFO", name: str = "gmaps_scraper", ts: str = "10:41:08") -> str:
    return f"{ts} {level:<7} {name}: {msg}"


def feed_all(progress: RunProgress, *lines: str) -> list[dict]:
    events = []
    for ln in lines:
        events += progress.feed(ln)
    return events


def test_full_run_sequence():
    p = RunProgress()
    events = feed_all(
        p,
        line("Log detallado en C:\\logs\\scraper.log"),
        line("Búsqueda #2 creada · zona: 2 km alrededor de -31.383496, -64.205232"),
        line("Filtro de zona: 2.00 km alrededor de -31.383496, -64.205232"),
        line("1 rubro(s) × 9 punto(s) = 9 búsqueda(s): veterinarias"),
        line("[3/9] veterinarias · https://www.google.com/maps/search/veterinarias/@-31.38,-64.20,15z"),
        line("Cargando resultados: 20 tarjetas", name=EXT),
        line("4 negocios fuera de la zona descartados", name=EXT),
        line("5 tarjetas nuevas para procesar", name=EXT),
        line("Abriendo ficha 2/5: Veterinaria Pulgas", name=EXT),
    )
    assert [e["kind"] for e in events] == ["browser", "ready", "zone", "plan", "search", "outside", "cards"]
    snap = p.snapshot()
    assert snap["search"] == {"current": 3, "total": 9}
    assert snap["cards"] == {"current": 2, "total": 5}
    assert snap["category"] == "veterinarias"
    assert snap["phase"] == "Leyendo ficha 2/5: Veterinaria Pulgas"
    assert snap["problems"] == 0 and snap["stopping"] is False


def test_result_line_becomes_activity_with_labels():
    p = RunProgress()
    [ev] = p.feed(line("  + Clínica Veterinaria Seres | Cirugía y Tr score= 50 web=custom_domain reseñas=181"))
    assert ev["kind"] == "result"
    assert ev["score"] == 50 and ev["reviews"] == 181 and ev["website_type"] == "custom_domain"
    assert ev["name"] == "Clínica Veterinaria Seres | Cirugía y Tr"
    assert "Dominio propio" in ev["text"]

    [ev] = p.feed(line("  + Kiosco Horacio                           score= 80 web=none          reseñas=5"))
    assert "Sin web" in ev["text"]


def test_search_line_without_category_and_new_search_resets_cards():
    p = RunProgress()
    feed_all(p, line("[1/1] https://www.google.com/maps/search/x"))
    assert p.snapshot()["category"] is None and p.snapshot()["search"] == {"current": 1, "total": 1}
    feed_all(p, line("3 tarjetas nuevas para procesar", name=EXT), line("[2/4] cafeterias · https://x"))
    assert p.snapshot()["cards"] == {"current": 0, "total": 0}


def test_warnings_and_errors_are_counted():
    p = RunProgress()
    [ev] = p.feed(line("No se pudo abrir 'X' desde el feed (Timeout)", level="WARNING", name=EXT))
    assert ev["kind"] == "warning" and ev["level"] == "WARNING"
    p.feed(line("Falló la búsqueda https://x", level="ERROR"))
    assert p.snapshot()["problems"] == 2


def test_category_done_empty_stop_and_summary():
    p = RunProgress()
    events = feed_all(
        p,
        line("Rubro 'peluquerias': 7 leads nuevos"),
        line("Sin resultados: https://www.google.com/maps/search/x", name=EXT),
        line("Búsqueda detenida por el usuario: se conservan 7 resultados"),
        line("Resumen: búsqueda #4, 7 resultados, 0 duplicados"),
    )
    assert [e["kind"] for e in events] == ["category", "empty", "stop"]
    assert events[0]["count"] == 7
    assert p.snapshot()["phase"] == "Terminando…"


def test_unknown_and_malformed_lines_are_ignored():
    p = RunProgress()
    assert p.feed("") == []
    assert p.feed("Traceback (most recent call last):") == []
    assert p.feed("Listo: búsqueda #4 con 7 resultados para revisar, 0 duplicados descartados.") == []
    assert p.feed(line("Algo que no reconocemos")) == []
    assert p.activity == []


def test_windows_line_endings_and_activity_cap():
    p = RunProgress()
    [ev] = p.feed(line("Rubro 'x': 1 leads nuevos") + "\r\n")
    assert ev["kind"] == "category"
    for i in range(300):
        p.feed(line(f"Rubro 'r{i}': {i} leads nuevos"))
    assert len(p.activity) == 200  # no crece sin límite en búsquedas largas


def test_cards_out_of_the_requested_range_show_up_in_the_activity():
    p = RunProgress()
    events = feed_all(p, line("4 negocios fuera del rango pedido (reseñas o estrellas) descartados sin abrir su ficha", name=EXT))
    assert [(e["kind"], e["text"]) for e in events] == [("outside", "4 negocios fuera del rango de reseñas o estrellas descartados")]
