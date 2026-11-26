"""Pruebas de Settings: alias, CSV de orígenes, defaults y secretos."""

import os

import pytest
from pydantic import ValidationError

from app.settings import Settings, export_langsmith_env, get_settings


def test_alias_openai_api_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "legacy")
    assert Settings().openrouter_api_key.get_secret_value() == "legacy"


def test_allowed_origins_csv(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://a.com, http://b.com")
    assert Settings().allowed_origins == ["http://a.com", "http://b.com"]


def test_allowed_origins_default():
    assert Settings().allowed_origins == ["http://localhost:5173"]


def test_defaults_topes_deep():
    s = Settings()
    assert s.deep_max_tokens == 400_000
    assert s.deep_max_searches == 12
    assert s.deep_max_tool_calls == 40
    assert s.deep_max_usd == 0.50
    assert s.deep_timeout_s == 240
    assert s.deep_concurrency == 2


def test_repr_no_expone_secretos():
    text = repr(Settings())
    assert "test-key" not in text
    assert "**********" in text


def test_get_settings_cacheado():
    assert get_settings() is get_settings()


@pytest.mark.parametrize("name", ["API_KEY", "TAVILY_API_KEY", "OPENROUTER_API_KEY"])
def test_clave_vacia_rechazada(monkeypatch, name):
    monkeypatch.setenv(name, "  ")
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DEEP_MAX_TOKENS", "0"),
        ("DEEP_MAX_USD", "0"),
        ("DEEP_CONCURRENCY", "-1"),
        ("MAX_UPLOAD_MB", "0"),
        ("DOCX_TTL_HOURS", "0"),
    ],
)
def test_topes_deben_ser_positivos(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_allowed_origins_json_invalido(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "[roto")
    with pytest.raises(ValidationError, match="ALLOWED_ORIGINS inválido"):
        Settings()


def _isolated_environ(monkeypatch) -> dict:
    """Reemplaza os.environ por una copia sin variables de LangSmith (no deja residuos)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("LANGSMITH_")}
    monkeypatch.setattr(os, "environ", env)
    return env


def test_export_langsmith_env_only_with_tracing_and_key(monkeypatch):
    env = _isolated_environ(monkeypatch)
    export_langsmith_env(Settings(langsmith_tracing=False, langsmith_api_key="k"))
    export_langsmith_env(Settings(langsmith_tracing=True))
    assert not [k for k in env if k.startswith("LANGSMITH_")]

    export_langsmith_env(
        Settings(langsmith_tracing=True, langsmith_api_key="k", langsmith_project="p")
    )
    assert {k: v for k, v in env.items() if k.startswith("LANGSMITH_")} == {
        "LANGSMITH_TRACING": "true",
        "LANGSMITH_API_KEY": "k",
        "LANGSMITH_PROJECT": "p",
    }


def test_export_langsmith_env_does_not_override(monkeypatch):
    env = _isolated_environ(monkeypatch)
    env["LANGSMITH_API_KEY"] = "shell"
    export_langsmith_env(Settings(langsmith_tracing=True, langsmith_api_key="dotenv"))
    assert env["LANGSMITH_API_KEY"] == "shell"
