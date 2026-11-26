"""Aplicación FastAPI."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.routes_chat import router as chat_router
from api.routes_documents import router as documents_router
from api.security import BodyLimitMiddleware, CrossSiteRequestMiddleware
from bootstrap import Resources, open_runtime
from settings import OriginsSettings, Settings

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, resources: Resources | None = None) -> FastAPI:
    """Construye la app; los ajustes y recursos se crean perezosamente en el lifespan.

    `resources` permite inyectar recursos falsos en los tests (sin red).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_runtime(settings, resources) as runtime:
            app.state.settings = runtime.settings
            app.state.resources = runtime.resources
            app.state.store = runtime.resources.store
            app.state.tavily = runtime.resources.tavily
            app.state.whitelist = runtime.resources.whitelist
            app.state.checkpointer = runtime.checkpointer
            app.state.threads = runtime.threads
            app.state.graph = runtime.graph
            app.state.chat = runtime.chat
            yield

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
