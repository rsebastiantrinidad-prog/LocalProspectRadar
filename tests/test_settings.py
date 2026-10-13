from gmaps_scraper.settings import get_setting, is_configured, parse_env_file


def test_parse_env_file_formats(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "﻿# comentario\n"
        "APIFY_TOKEN=abc123\n"
        "GROQ_API_KEY = \"con espacios y comillas\"\n"
        "GROQ_MODEL='modelo-x'   \n"
        "CON_COMENTARIO=valor # esto se ignora\n"
        "VACIA=\n"
        "sin igual\n"
        "\n", encoding="utf-8")
    values = parse_env_file(env)
    assert values["APIFY_TOKEN"] == "abc123"
    assert values["GROQ_API_KEY"] == "con espacios y comillas"
    assert values["GROQ_MODEL"] == "modelo-x"
    assert values["CON_COMENTARIO"] == "valor"
    assert values["VACIA"] == "" and "sin igual" not in values


def test_missing_file_is_empty(tmp_path):
    assert parse_env_file(tmp_path / "no_existe.env") == {}
    assert get_setting("X_NO_EXISTE", env_file=tmp_path / "no_existe.env") is None
    assert get_setting("X_NO_EXISTE", "por defecto", env_file=tmp_path / "no_existe.env") == "por defecto"


def test_environment_overrides_file_and_empty_is_not_configured(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("APIFY_TOKEN=del_archivo\nGROQ_API_KEY=\n", encoding="utf-8")
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert get_setting("APIFY_TOKEN", env_file=env) == "del_archivo"
    assert is_configured("APIFY_TOKEN", env_file=env) is True
    assert is_configured("GROQ_API_KEY", env_file=env) is False  # vacía = sin configurar

    monkeypatch.setenv("APIFY_TOKEN", "  del_entorno  ")
    assert get_setting("APIFY_TOKEN", env_file=env) == "del_entorno"
