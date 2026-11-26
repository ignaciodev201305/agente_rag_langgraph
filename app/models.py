"""Modelos vía OpenRouter: whitelist con capacidades, chat models, embeddings y costo."""

from dataclasses import dataclass

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.settings import Settings

# Precios en USD por 1M de tokens, verificados en OpenRouter el 2026-11-26.
HAIKU_INPUT_USD_PER_M = 0.10
HAIKU_OUTPUT_USD_PER_M = 0.50
DEEPSEEK_INPUT_USD_PER_M = 0.0507
DEEPSEEK_OUTPUT_USD_PER_M = 0.2028

CHAT_TIMEOUT_S = 60
EMBEDDING_MAX_RETRIES = 6


@dataclass(frozen=True)
class ModelSpec:
    """Modelo permitido, con su soporte de tools y precios por 1M de tokens."""

    id: str
    label: str
    supports_tools: bool
    input_usd_per_m: float
    output_usd_per_m: float


def build_model_whitelist(settings: Settings) -> dict[str, ModelSpec]:
    """Devuelve los modelos permitidos indexados por id (los ids vienen de Settings)."""
    specs = [
        ModelSpec(
            settings.fast_model,
            "Claude Haiku 5.5",
            True,
            HAIKU_INPUT_USD_PER_M,
            HAIKU_OUTPUT_USD_PER_M,
        ),
        ModelSpec(
            settings.deep_model,
            "DeepSeek V4.1 Flash",
            True,
            DEEPSEEK_INPUT_USD_PER_M,
            DEEPSEEK_OUTPUT_USD_PER_M,
        ),
    ]
    return {spec.id: spec for spec in specs}


def build_chat_model(
    settings: Settings,
    model_id: str,
    *,
    temperature: float = 0,
    callbacks: list[BaseCallbackHandler] | None = None,
) -> BaseChatModel:
    """Construye un ChatOpenAI apuntando a OpenRouter; rechaza ids fuera de la whitelist.

    `callbacks` corren en cada llamada al modelo (lo usa el conteo de consumo).
    """
    if model_id not in build_model_whitelist(settings):
        raise ValueError(f"Modelo no permitido: {model_id}")
    return ChatOpenAI(
        model=model_id,
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key,
        use_responses_api=False,  # OpenRouter habla Chat Completions
        stream_usage=True,  # para que el streaming traiga usage_metadata
        temperature=temperature,
        timeout=CHAT_TIMEOUT_S,
        max_retries=2,
        callbacks=callbacks,
    )


def build_embeddings(settings: Settings) -> OpenAIEmbeddings:
    """Construye los embeddings vía OpenRouter."""
    return OpenAIEmbeddings(
        model=settings.embedding_model,
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key,
        check_embedding_ctx_length=False,  # OpenRouter no usa el tokenizer tiktoken del modelo
        # El proveedor de embeddings puede cortar con 429 en ráfagas: con más reintentos el
        # backoff exponencial del cliente (hasta 8 s entre intentos) llega a esperar ~20 s.
        max_retries=EMBEDDING_MAX_RETRIES,
    )


def estimate_cost_usd(spec: ModelSpec, input_tokens: int, output_tokens: int) -> float:
    """Estima el costo en USD de una llamada según los precios del modelo."""
    return (input_tokens * spec.input_usd_per_m + output_tokens * spec.output_usd_per_m) / 1_000_000
