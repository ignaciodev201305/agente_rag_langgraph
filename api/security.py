"""Autenticación de la API por header X-API-Key."""

import secrets

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

MAX_JSON_BODY_BYTES = 64 * 1024
MAX_UPLOAD_FILES = 10
MULTIPART_OVERHEAD_BYTES = 1024 * 1024


async def require_api_key(request: Request) -> None:
    """Valida el header X-API-Key contra la clave de la app; responde 401 si no coincide."""
    expected = request.app.state.settings.api_key.get_secret_value().encode()
    received = request.headers.get("X-API-Key", "").encode()
    if not secrets.compare_digest(received, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key inválida o ausente",
        )


SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Valores de Sec-Fetch-Site que indican que el pedido no viene de otro sitio.
SAME_ORIGIN_SITES = frozenset({"same-origin", "none"})


class CrossSiteRequestMiddleware:
    """Rechaza con 403 los pedidos que modifican estado y vienen de otro sitio (CSRF).

    El proxy de Vite agrega la API key a todo lo que llega a su puerto, así que la key sola
    no distingue al cliente propio de una página ajena que manda un POST simple (sin
    preflight, que CORS no frena). Se acepta el pedido si `Sec-Fetch-Site` dice que es del
    mismo origen o si `Origin` está en `ALLOWED_ORIGINS`. Los clientes que no son navegadores
    (curl, tests) no mandan ninguno de los dos headers y pasan; los navegadores no permiten
    falsificarlos desde una página.
    """

    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        self.app = app
        self.allowed = frozenset(allowed_origins)

    def _allowed(self, origin: str | None, site: str | None) -> bool:
        if site is not None:
            return site in SAME_ORIGIN_SITES or origin in self.allowed
        return origin is None or origin in self.allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Deja pasar métodos seguros y pedidos del mismo sitio; corta el resto antes del body."""
        if scope["type"] != "http" or scope["method"] in SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        origin = headers.get(b"origin")
        site = headers.get(b"sec-fetch-site")
        if self._allowed(
            origin.decode("latin-1") if origin is not None else None,
            site.decode("latin-1").lower() if site is not None else None,
        ):
            await self.app(scope, receive, send)
            return
        response = JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": "Origen no permitido"},
        )
        await response(scope, receive, send)


class BodyTooLargeError(Exception):
    """El body superó el tope cuando la respuesta ya había empezado (se corta la conexión)."""


class BodyLimitMiddleware:
    """Acota el tamaño del body con 413: JSON 64 KB; multipart 10 archivos de `max_upload_mb`.

    Primero mira `Content-Length`; además cuenta los bytes que entrega `receive`, así que el
    tope también aplica a bodies chunked. Si se pasa antes de que empiece la respuesta,
    responde 413 (descartando el 400/422 con que FastAPI reportaría el error de lectura); si
    ya empezó, lanza `BodyTooLargeError` y se corta la conexión.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def _limit(scope: Scope, content_type: str) -> int | None:
        if content_type.startswith("application/json"):
            return MAX_JSON_BODY_BYTES
        if content_type.startswith("multipart/"):
            max_file = scope["app"].state.settings.max_upload_mb * 1024 * 1024
            return max_file * MAX_UPLOAD_FILES + MULTIPART_OVERHEAD_BYTES
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Aplica el tope por Content-Length y por bytes recibidos."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        limit = self._limit(scope, headers.get(b"content-type", b"").decode("latin-1").lower())
        if limit is None:
            await self.app(scope, receive, send)
            return

        response = JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content={"detail": "El cuerpo del request es demasiado grande"},
        )
        length = headers.get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            await response(scope, receive, send)
            return

        received = 0
        exceeded = False
        started = False

        async def counting_receive() -> dict:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise BodyTooLargeError
            return message

        async def tracking_send(message: dict) -> None:
            nonlocal started
            if exceeded and not started:
                return  # FastAPI convierte el error de lectura en 400/422: se descarta
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except BodyTooLargeError:
            pass
        if exceeded:
            if started:
                raise BodyTooLargeError
            await response(scope, receive, send)
