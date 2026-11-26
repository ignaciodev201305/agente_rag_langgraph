"""Configuración de la aplicación leída desde variables de entorno y `.env`."""

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class OriginsSettings(BaseSettings):
    """Orígenes CORS; se separa para construir la app sin exigir las claves al importar."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # NoDecode: se acepta CSV o JSON, ver el validador.
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    # Expone /docs, /redoc y /openapi.json (sin auth); apagado por defecto.
    enable_docs: bool = False

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _parse_origins(cls, value: object) -> object:
        """Acepta una lista, un JSON o un CSV de orígenes."""
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                try:
                    return json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError("ALLOWED_ORIGINS inválido") from exc
            return [item.strip() for item in text.split(",") if item.strip()]
        return value


class Settings(OriginsSettings):
    """Ajustes de la app: claves, modelos, rutas, CORS y topes del modo deep."""

    # Claves, sin valores por defecto.
    # OPENAI_API_KEY se acepta de forma temporal por compatibilidad con el legacy.
    openrouter_api_key: SecretStr = Field(
        validation_alias=AliasChoices("OPENROUTER_API_KEY", "OPENAI_API_KEY")
    )
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    tavily_api_key: SecretStr
    api_key: SecretStr

    # Rutas y archivos
    data_dir: Path = Path("data")
    chroma_dir: Path = Path("data/chroma")
    checkpoint_path: Path = Path("data/checkpoints.sqlite")
    docx_dir: Path = Path("data/docx")
    docx_ttl_hours: int = Field(72, gt=0)
    max_upload_mb: int = Field(20, gt=0)

    # Modelos (slugs de OpenRouter)
    fast_model: str = "anthropic/claude-haiku-5.5"
    deep_model: str = "deepseek/deepseek-v4.1-flash"
    embedding_model: str = "baai/bge-m3"

    # Ventana de contexto efectiva de los agentes: el historial se resume al 85 % de esto.
    # Máximo 1M, la ventana de los modelos configurados.
    context_window_tokens: int = Field(200_000, gt=0, le=1_000_000)

    # Topes de gasto: por día (todas las corridas) y por corrida del modo fast
    daily_max_usd: float = Field(5.0, gt=0)
    fast_max_usd: float = Field(0.10, gt=0)

    # Topes del modo deep
    fast_max_tool_calls: int = Field(6, gt=0)

    deep_max_tokens: int = Field(400_000, gt=0)
    deep_max_searches: int = Field(12, gt=0)
    deep_max_tool_calls: int = Field(40, gt=0)
    deep_max_usd: float = Field(0.50, gt=0)
    deep_timeout_s: int = Field(240, gt=0)
    deep_concurrency: int = Field(2, gt=0)

    log_level: str = "INFO"

    # LangSmith (opcional). LangChain lo lee de os.environ, no del .env: ver export_langsmith_env.
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str | None = None

    @field_validator("openrouter_api_key", "tavily_api_key", "api_key")
    @classmethod
    def _not_empty(cls, value: SecretStr) -> SecretStr:
        """Rechaza claves vacías (una API_KEY vacía dejaría pasar requests sin header)."""
        if not value.get_secret_value().strip():
            raise ValueError("la clave no puede estar vacía")
        return value


def export_langsmith_env(settings: Settings) -> None:
    """Exporta a `os.environ` las variables de LangSmith si el tracing está activo y hay clave.

    LangChain las toma del entorno del proceso y los ajustes leen también el `.env`; sin
    esto, las que solo están en el `.env` no activan las trazas. No pisa lo ya exportado.
    """
    if not settings.langsmith_tracing or settings.langsmith_api_key is None:
        return
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key.get_secret_value())
    if settings.langsmith_project:
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)


@lru_cache
def get_settings() -> Settings:
    """Devuelve los ajustes de la app, cacheados."""
    return Settings()
