from gmaps_scraper.config import BASE_DIR
from gmaps_scraper.settings import parse_env_file


def test_env_example_template_has_no_values():
    """`.env.example` se sube a git: tiene que ser siempre una plantilla vacía. Las claves van en `.env`."""
    filled = [name for name, value in parse_env_file(BASE_DIR / ".env.example").items() if value]
    assert not filled, f"Se pegaron valores en .env.example ({', '.join(filled)}). Movelos a .env y dejá la plantilla vacía."
