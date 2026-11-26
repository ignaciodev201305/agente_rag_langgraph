import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import aiosqlite
from langchain_core.embeddings import Embeddings
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from tavily import AsyncTavilyClient

from harness.agents.budget import ModelUsageCallback
from harness.agents.deep import build_deep_agent
from harness.agents.fast import build_fast_agent
from harness.graph import build_graph
from harness.tools import build_report_tool, build_tools
from integrations.models import ModelSpec, build_chat_model, build_embeddings, build_model_whitelist
from logging_config import configure_logging
from persistence.checkpoints import checkpoint_serde
from persistence.docx_export import cleanup_expired
from persistence.rag.store import DocumentStore
from persistence.threads import ThreadIndex
from services.chat import ChatService
from settings import Settings, export_langsmith_env, get_settings

logger = logging.getLogger(__name__)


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


@dataclass
class Runtime:
    settings: Settings
    resources: Resources
    checkpointer: AsyncSqliteSaver
    threads: ThreadIndex
    graph: Any
    chat: ChatService


@asynccontextmanager
async def open_runtime(
    settings: Settings | None = None, resources: Resources | None = None
) -> AsyncIterator[Runtime]:
    resolved = settings or get_settings()
    configure_logging(resolved.log_level)
    export_langsmith_env(resolved)
    resolved.data_dir.mkdir(parents=True, exist_ok=True)
    resolved.docx_dir.mkdir(parents=True, exist_ok=True)
    resolved.chroma_dir.mkdir(parents=True, exist_ok=True)
    resolved.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    res = resources or build_resources(resolved)
    async with AsyncExitStack() as stack:
        # Se registra primero para que Tavily se cierre aunque falle el resto del arranque.
        close = getattr(res.tavily, "close", None)
        if close is not None:
            stack.push_async_callback(close)
        conn = await stack.enter_async_context(aiosqlite.connect(resolved.checkpoint_path))
        checkpointer = AsyncSqliteSaver(conn, serde=checkpoint_serde())
        threads = await stack.enter_async_context(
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
                model_id: build_chat_model(resolved, model_id, callbacks=[ModelUsageCallback(spec)])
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
        logger.info("Arrancando la API (data_dir=%s)", resolved.data_dir)
        yield Runtime(
            resolved,
            res,
            checkpointer,
            threads,
            graph,
            ChatService(
                threads,
                res.store,
                res.whitelist,
                resolved.daily_max_usd,
                resolved.fast_max_usd,
                resolved.deep_max_usd,
            ),
        )
        logger.info("Apagando la API")
