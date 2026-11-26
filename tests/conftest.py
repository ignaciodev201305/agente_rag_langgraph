"""Fixtures compartidas: entorno falso y cache de settings limpio."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.settings import Settings, get_settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def fake_env(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[None]:
    """Fija claves falsas, aísla del .env real y limpia el cache de get_settings.

    No actúa en los tests `live`: esos usan las claves reales (ver `live_settings`).
    """
    if request.node.get_closest_marker("live"):
        yield
        return
    monkeypatch.chdir(tmp_path)
    for name in ("OPENAI_API_KEY", "ALLOWED_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    monkeypatch.setenv("API_KEY", "test-key")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def live_settings() -> Settings:
    """Ajustes reales (entorno y `.env` del repo) para los tests `live`."""
    return Settings(_env_file=ROOT / ".env")
