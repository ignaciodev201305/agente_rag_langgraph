"""Rutas de chat: `POST /api/chat` (SSE o JSON) y el historial de conversaciones."""

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.sse import format_sse_event
from langchain_core.messages import AIMessageChunk

from api.security import require_api_key
from harness.context import AgentContext
from harness.graph import visible_text
from harness.runtime import invoke_turn, read_state, stream_turn
from schemas import (
    ChatRequest,
    ChatResponse,
    ContextUsage,
    ThreadMessage,
    ThreadPage,
)
from services.chat import (
    DailyBudgetExceeded,
    ModelNotAllowed,
    SourcesNotAvailable,
    log_run,
    message_citations,
    message_text,
    record_turn,
    turn_result,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])

GENERIC_ERROR = "Ocurrió un error al procesar la consulta. Probá de nuevo."
SUMMARY_SOURCE = "summarization"


def _sse(event: str, data: dict[str, Any]) -> bytes:
    """Codifica un evento SSE con payload JSON."""
    return format_sse_event(data_str=json.dumps(data, ensure_ascii=False), event=event)


class StreamTranslator:
    """Traduce los `StreamPart` del grafo a eventos del contrato SSE (token, progress, tool).

    Los tokens solo salen del agente que responde al usuario: el fast, o el orquestador del
    deep. Se filtra por `ns` (un solo nivel: el nodo `<modo>_agent`; los subagentes viven un
    nivel más abajo, dentro de la tool `task`) y por la metadata del mensaje (nodo `model`
    y `lc_agent_name`), lo que además excluye el resumen automático.
    """

    def __init__(self, mode: str) -> None:
        self._agent = f"{mode}_agent"
        self._todos: list[Any] = []
        self._active: str | None = None

    def _is_answering_agent(self, ns: tuple[str, ...]) -> bool:
        return len(ns) == 1 and ns[0].startswith(f"{self._agent}:")

    def _progress(self) -> tuple[str, dict[str, Any]]:
        return "progress", {"todos": self._todos, "active_subagent": self._active}

    def _on_update(self, data: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        """Eventos `progress` a partir de los updates del orquestador deep."""
        events: list[tuple[str, dict[str, Any]]] = []
        for node, update in data.items():
            for item in update if isinstance(update, list) else [update]:
                if not isinstance(item, dict):
                    continue
                if node == "tools":
                    todos = item.get("todos")
                    if todos is not None and todos != self._todos:
                        self._todos = todos
                        events.append(self._progress())
                    if self._active is not None and item.get("messages"):
                        self._active = None  # terminó la delegación
                        events.append(self._progress())
                elif node == "model":
                    for message in item.get("messages", []):
                        for call in getattr(message, "tool_calls", None) or []:
                            subagent = (call.get("args") or {}).get("subagent_type")
                            if call["name"] == "task" and subagent:
                                self._active = str(subagent)
                                events.append(self._progress())
        return events

    def feed(self, part: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        """Devuelve los eventos `(nombre, payload)` que corresponden a un StreamPart."""
        kind, ns, data = part["type"], tuple(part["ns"]), part["data"]
        if kind == "messages":
            message, meta = data
            if (
                isinstance(message, AIMessageChunk)
                and self._is_answering_agent(ns)
                and meta.get("langgraph_node") == "model"
                and meta.get("lc_agent_name") == self._agent
                and message.text
            ):
                return [("token", {"text": message.text})]
        elif kind == "custom":
            if isinstance(data, dict) and "tool" in data and "status" in data:
                return [("tool", {"name": data["tool"], "status": data["status"]})]
        elif kind == "updates" and self._is_answering_agent(ns) and self._agent == "deep_agent":
            return self._on_update(data)
        return []


async def _event_stream(
    graph: Any,
    threads: Any,
    graph_input: dict[str, Any],
    config: dict,
    context: AgentContext,
    body: ChatRequest,
    reservation_id: str,
) -> AsyncIterator[bytes]:
    """Corre el grafo y emite los eventos SSE; termina con `done` o con `error`.

    El thread se registra en el índice solo si la corrida fue exitosa.
    """
    thread_id = config["configurable"]["thread_id"]
    started = time.perf_counter()
    translator = StreamTranslator(body.mode)
    try:
        # aclosing: si el cliente se desconecta (CancelledError) el stream del grafo se
        # cierra y la corrida se cancela con él.
        async with aclosing(stream_turn(graph, graph_input, config, context)) as stream:
            async for part in stream:
                for event, payload in translator.feed(part):
                    yield _sse(event, payload)
        values = await read_state(graph, config)
        result = turn_result(values)
        await record_turn(threads, thread_id, body.query, result, reservation_id)
    except Exception:
        logger.exception("Falló la corrida del chat (modo %s)", body.mode)
        yield _sse("error", {"message": GENERIC_ERROR})
        return
    done: dict[str, Any] = {"thread_id": thread_id, **result.model_dump()}
    # Contrato: `document_id` y `context` solo aparecen si hay dato.
    for key in ("document_id", "context"):
        if done[key] is None:
            del done[key]
    log_run(body.mode, body.query, started, result.usage, result.truncated)
    yield _sse("done", done)


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request):
    """Responde una consulta: SSE con `stream=true` (default) o un JSON con `stream=false`.

    `model` aplica solo al modo fast; el deep usa sus propios modelos y lo ignora.
    """
    state = request.app.state
    try:
        graph_input, config, context, reservation_id = await state.chat.prepare(body)
    except ModelNotAllowed as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except SourcesNotAvailable as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Documentos no disponibles en este hilo: {', '.join(exc.missing)}",
        ) from None
    except DailyBudgetExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    thread_id = context.thread_id

    if body.stream:
        return StreamingResponse(
            _event_stream(
                state.graph, state.threads, graph_input, config, context, body, reservation_id
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    started = time.perf_counter()
    try:
        values = await invoke_turn(state.graph, graph_input, config, context)
    except Exception:
        logger.exception("Falló la corrida del chat (modo %s)", body.mode)
        raise HTTPException(status_code=500, detail="Error interno") from None
    result = turn_result(values)
    await record_turn(state.threads, thread_id, body.query, result, reservation_id)
    log_run(body.mode, body.query, started, result.usage, result.truncated)
    return ChatResponse(thread_id=thread_id, **result.model_dump())


@router.get("/threads", response_model=ThreadPage)
async def list_threads(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> ThreadPage:
    """Lista las conversaciones, la más reciente primero."""
    rows = await request.app.state.threads.list(limit + 1, offset)  # uno de más: hay otra página
    has_more = len(rows) > limit
    next_offset = offset + limit if has_more else None
    return ThreadPage(items=rows[:limit], limit=limit, offset=offset, next_offset=next_offset)


@router.get("/threads/{thread_id}/context", response_model=ContextUsage | None)
async def get_thread_context(thread_id: uuid.UUID, request: Request) -> ContextUsage | None:
    """Ocupación del contexto en el último turno de la conversación (null si no hay dato)."""
    state = request.app.state
    canonical = str(thread_id)
    if not await state.threads.exists(canonical):
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    values = await read_state(state.graph, {"configurable": {"thread_id": canonical}})
    context = values.get("context")
    return ContextUsage(**context) if context else None


@router.get("/threads/{thread_id}", response_model=list[ThreadMessage])
async def get_thread(thread_id: uuid.UUID, request: Request) -> list[ThreadMessage]:
    """Devuelve los mensajes `human` y `ai` con texto de una conversación (sin tools)."""
    state = request.app.state
    canonical = str(thread_id)
    if not await state.threads.exists(canonical):
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    values = await read_state(state.graph, {"configurable": {"thread_id": canonical}})
    messages: list[ThreadMessage] = []
    for message in values.get("messages", []):
        if message.type not in ("human", "ai"):
            continue
        # El resumen automático entra como HumanMessage, pero no lo escribió el usuario.
        if message.additional_kwargs.get("lc_source") == SUMMARY_SOURCE:
            continue
        text = message_text(message)
        citations = message_citations(message) if message.type == "ai" else []
        if message.type == "ai":
            # El informe deep adjunto es para el modelo; el usuario lo descarga como DOCX.
            text = visible_text(text)
        if text:
            messages.append(ThreadMessage(role=message.type, content=text, citations=citations))
    return messages
