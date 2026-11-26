"""Aplicación FastAPI: lifespan, CORS, manejo de errores y /health."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import aiosqlite
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langchain_core.embeddings import Embeddings
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from tavily import AsyncTavilyClient

from app.agents.budget import ModelUsageCallback
from app.agents.deep import build_deep_agent
from app.agents.fast import build_fast_agent
from app.api.routes_chat import router as chat_router
from app.api.routes_documents import router as documents_router
from app.api.security import BodyLimitMiddleware, CrossSiteRequestMiddleware
from app.docx_export import cleanup_expired
from app.graph import build_graph
from app.logging_config import configure_logging
from app.models import ModelSpec, build_chat_model, build_embeddings, build_model_whitelist
from app.rag.store import DocumentStore
from app.settings import OriginsSettings, Settings, export_langsmith_env, get_settings
from app.threads import ThreadIndex
from app.tools import build_report_tool, build_tools

logger = logging.getLogger(__name__)


# Tipos propios que el checkpoint puede deserializar (el DocumentModel vive en el estado).
CHECKPOINT_ALLOWED_TYPES = [
    ("app.schemas", "DocumentModel"),
    ("app.schemas", "Section"),
    ("app.schemas", "Paragraph"),
]


def checkpoint_serde() -> JsonPlusSerializer:
    """Serializador con allowlist explícita de msgpack.

    `saver.with_allowlist()` no hace nada en el modo por defecto de langgraph (que permite
    todo con un warning), así que la lista se pasa al construir el saver.
    """
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_ALLOWED_TYPES)


@dataclass
class Resources:
    """Recursos compartidos que se crean una vez en el lifespan."""

    embeddings: Embeddings
    store: DocumentStore
    tavily: AsyncTavilyClient
    whitelist: dict[str, ModelSpec]
    # Si se inyectan (tests), el lifespan no construye el agente rápido, el deep ni el grafo.
    fast_agent: Any = None
    deep_agent: Any = None
    graph: Any = None


def build_resources(settings: Settings) -> Resources:
    """Crea embeddings, almacén vectorial, cliente Tavily y whitelist de modelos."""
    embeddings = build_embeddings(settings)
    return Resources(
        embeddings=embeddings,
        store=DocumentStore(embeddings, str(settings.chroma_dir)),
        tavily=AsyncTavilyClient(api_key=settings.tavily_api_key.get_secret_value()),
        whitelist=build_model_whitelist(settings),
    )


def create_app(settings: Settings | None = None, resources: Resources | None = None) -> FastAPI:
    """Construye la app; los ajustes y recursos se crean perezosamente en el lifespan.

    `resources` permite inyectar recursos falsos en los tests (sin red).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = settings or get_settings()
        configure_logging(resolved.log_level)
        export_langsmith_env(resolved)
        app.state.settings = resolved
        resolved.data_dir.mkdir(parents=True, exist_ok=True)
        resolved.docx_dir.mkdir(parents=True, exist_ok=True)
        resolved.chroma_dir.mkdir(parents=True, exist_ok=True)
        resolved.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        res = resources or build_resources(resolved)
        app.state.resources = res
        app.state.store = res.store
        app.state.tavily = res.tavily
        app.state.whitelist = res.whitelist
        async with AsyncExitStack() as stack:
            # Se registra primero para que Tavily se cierre aunque falle el resto del arranque.
            close = getattr(res.tavily, "close", None)
            if close is not None:
                stack.push_async_callback(close)
            conn = await stack.enter_async_context(aiosqlite.connect(resolved.checkpoint_path))
            checkpointer = AsyncSqliteSaver(conn, serde=checkpoint_serde())
            app.state.checkpointer = checkpointer
            app.state.threads = await stack.enter_async_context(
                ThreadIndex.open(resolved.checkpoint_path.with_name("threads.sqlite"))
            )
            removed = await asyncio.to_thread(
                cleanup_expired, resolved.docx_dir, resolved.docx_ttl_hours
            )
            if removed:
                logger.info("Se borraron %d DOCX vencidos", removed)
            graph = res.graph
            if graph is None:
                # Los chat models de la whitelist se construyen una vez y se comparten.
                # El callback cuenta las llamadas que no pasan por BudgetMiddleware (resúmenes).
                models = {
                    model_id: build_chat_model(
                        resolved, model_id, callbacks=[ModelUsageCallback(spec)]
                    )
                    for model_id, spec in build_model_whitelist(resolved).items()
                }
                fast = models[resolved.fast_model]
                deep = models[resolved.deep_model]
                tools = build_tools(res.store, res.tavily)
                # Los agentes internos van con checkpointer=False: corren dentro de un nodo
                # del grafo y solo el grafo padre persiste estado.
                fast_agent = res.fast_agent or build_fast_agent(
                    model=fast,
                    fallback_model=deep,
                    # El resumen usa el modelo más barato.
                    summary_model=deep,
                    # El agente rápido además puede generar un informe DOCX a pedido.
                    tools=[*tools, build_report_tool()],
                    checkpointer=False,
                    max_tool_calls=resolved.fast_max_tool_calls,
                    model_specs=res.whitelist,
                    models=models,
                    context_window=resolved.context_window_tokens,
                    primary_model_id=resolved.fast_model,
                )
                deep_agent = res.deep_agent or build_deep_agent(
                    orchestrator_model=deep,
                    researcher_model=fast,
                    writer_model=deep,
                    tools=tools,
                    model_specs=res.whitelist,
                    checkpointer=False,
                    context_window=resolved.context_window_tokens,
                )
                graph = build_graph(
                    fast_agent=fast_agent,
                    deep_agent=deep_agent,
                    settings=resolved,
                    checkpointer=checkpointer,
                    deep_semaphore=asyncio.Semaphore(resolved.deep_concurrency),
                )
            app.state.graph = graph
            logger.info("Arrancando la API (data_dir=%s)", resolved.data_dir)
            yield
            logger.info("Apagando la API")

    # Config de arranque que no exige claves (como los orígenes CORS): docs apagadas por defecto.
    startup = settings or OriginsSettings()
    docs = {} if startup.enable_docs else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="Agente RAG", lifespan=lifespan, **docs)
    # Se agrega antes que CORS para que las respuestas 413 también lleven sus headers.
    app.add_middleware(BodyLimitMiddleware)

    # CORS necesita los orígenes al construir; se leen aparte para no exigir claves al importar.
    origins = startup.allowed_origins
    # Va por fuera del límite de body: un pedido de otro sitio se corta sin leerlo.
    app.add_middleware(CrossSiteRequestMiddleware, allowed_origins=origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key"],
    )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        """Registra el error y responde 500 sin detalles internos."""
        logger.exception("Error no controlado en %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Error interno"})

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Indica que el proceso está vivo; no requiere auth."""
        return {"status": "ok"}

    app.include_router(chat_router)
    app.include_router(documents_router)
    return app


app = create_app()
