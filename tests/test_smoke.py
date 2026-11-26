"""Pruebas de humo de la API: import, /health y la dependencia de API key."""

import importlib

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.security import require_api_key
from app.settings import Settings


def _make_app(tmp_path) -> tuple[FastAPI, Settings]:
    settings = Settings(data_dir=tmp_path / "data", docx_dir=tmp_path / "data" / "docx")
    app = create_app(settings)

    @app.get("/protegido", dependencies=[Depends(require_api_key)])
    async def protegido() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secreto interno")

    return app, settings


def test_import_sin_claves(monkeypatch):
    """Importar app.api.main no exige claves en el entorno."""
    for name in ("OPENROUTER_API_KEY", "TAVILY_API_KEY", "API_KEY"):
        monkeypatch.delenv(name, raising=False)
    import app.api.main as main

    importlib.reload(main)
    assert main.app is not None


def test_health_y_lifespan_crea_directorios(tmp_path):
    app, settings = _make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert settings.data_dir.is_dir()
    assert settings.docx_dir.is_dir()


def test_api_key(tmp_path):
    app, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/protegido").status_code == 401
        assert client.get("/protegido", headers={"X-API-Key": "mala"}).status_code == 401
        ok = client.get("/protegido", headers={"X-API-Key": "test-key"})
    assert ok.status_code == 200


def test_error_generico_sin_stack(tmp_path):
    app, _ = _make_app(tmp_path)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")
    assert response.status_code == 500
    assert response.json() == {"detail": "Error interno"}
