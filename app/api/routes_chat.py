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
from langchain_core.messages import AIMessage, AIMessageChunk, AnyMessage, HumanMessage

from app.api.security import require_api_key
from app.context import AgentContext
from app.graph import visible_text
from app.schemas import (
    ChatRequest,
    ChatResponse,
    ContextUsage,
    ThreadMessage,
    ThreadPage,
    TurnResult,
    Usage,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])

STREAM_MODES = ["updates", "messages", "custom"]
GENERIC_ERROR = "Ocurrió un error al procesar la consulta. Probá de nuevo."
SUMMARY_SOURCE = "summarization"


def message_text(message: AnyMessage) -> str:
    """Texto de un mensaje, leído de sus `content_blocks`."""
    return "".join(
        block["text"] for block in message.content_blocks if block["type"] == "text"
    ).strip()


def _sse(event: str, data: dict[str, Any]) -> bytes:
    """Codifica un evento SSE con payload JSON."""
    return format_sse_event(data_str=json.dumps(data, ensure_ascii=False), event=event)


def _usage_from(values: dict[str, Any]) -> Usage:
    """Usage del estado, con ceros si el turno no lo dejó."""
    return Usage(**(values.get("usage") or {}))


def _turn_result(values: dict[str, Any]) -> TurnResult:
    """Resultado del turno tal como quedó persistido: es la fuente de verdad para el cliente.

    `answer` es el texto visible del último AIMessage del estado (sin el informe deep que
    lleva adjunto para el modelo), igual al que devuelve después `GET /api/threads/{id}`.
    """
    last_ai = next(
        (m for m in reversed(values.get("messages", [])) if isinstance(m, AIMessage)), None
    )
    document_id = values.get("document_id")
    return TurnResult(
        answer=visible_text(message_text(last_ai)) if last_ai is not None else "",
        document_id=document_id,
        usage=_usage_from(values),
        truncated=bool(values.get("truncated")),
        unsourced=bool(values.get("unsourced")),
        context=values.get("context"),
    )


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


def _log_run(mode: str, query: str, started: float, usage: Usage, truncated: bool) -> None:
    """Registra modo, latencia, consumo y truncado; de la query solo el largo."""
    logger.info(
        "chat mode=%s query_len=%d latency_ms=%d tokens=%d cost_usd=%.6f truncated=%s",
        mode,
        len(query),
        (time.perf_counter() - started) * 1000,
        usage.tokens,
        usage.cost_usd,
        truncated,
    )


async def _event_stream(
    graph: Any,
    threads: Any,
    graph_input: dict[str, Any],
    config: dict,
    context: AgentContext,
    body: ChatRequest,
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
        async with aclosing(
            graph.astream(
                graph_input,
                config,
                context=context,
                stream_mode=STREAM_MODES,
                subgraphs=True,
                version="v2",
            )
        ) as stream:
            async for part in stream:
                for event, payload in translator.feed(part):
                    yield _sse(event, payload)
        values = (await graph.aget_state(config)).values
        await threads.touch(thread_id, body.query)
        await threads.add_spend(_usage_from(values).cost_usd)
    except Exception:
        logger.exception("Falló la corrida del chat (modo %s)", body.mode)
        yield _sse("error", {"message": GENERIC_ERROR})
        return
    result = _turn_result(values)
    done: dict[str, Any] = {"thread_id": thread_id, **result.model_dump()}
    # Contrato: `document_id` y `context` solo aparecen si hay dato.
    for key in ("document_id", "context"):
        if done[key] is None:
            del done[key]
    _log_run(body.mode, body.query, started, result.usage, result.truncated)
    yield _sse("done", done)


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request):
    """Responde una consulta: SSE con `stream=true` (default) o un JSON con `stream=false`.

    `model` aplica solo al modo fast; el deep usa sus propios modelos y lo ignora.
    """
    state = request.app.state
    if body.model is not None and body.model not in state.whitelist:
        raise HTTPException(status_code=422, detail="Modelo no permitido")
    spent = await state.threads.spent_today()
    if spent >= state.settings.daily_max_usd:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Se alcanzó el tope de gasto diario (US$ {state.settings.daily_max_usd:.2f}). "
                "Se reinicia a las 00:00 UTC."
            ),
        )
    thread_id = body.thread_id or str(uuid.uuid4())
    context = AgentContext(
        thread_id=thread_id,
        available_sources=tuple(await state.store.list_sources(thread_id)),
        model_id=body.model if body.mode == "fast" else None,
    )
    config = {"configurable": {"thread_id": thread_id}}
    graph_input = {"messages": [HumanMessage(body.query)], "mode": body.mode}

    if body.stream:
        return StreamingResponse(
            _event_stream(state.graph, state.threads, graph_input, config, context, body),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    started = time.perf_counter()
    try:
        out = await state.graph.ainvoke(graph_input, config, context=context, version="v2")
    except Exception:
        logger.exception("Falló la corrida del chat (modo %s)", body.mode)
        raise HTTPException(status_code=500, detail="Error interno") from None
    await state.threads.touch(thread_id, body.query)
    result = _turn_result(out.value)
    await state.threads.add_spend(result.usage.cost_usd)
    _log_run(body.mode, body.query, started, result.usage, result.truncated)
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
    snapshot = await state.graph.aget_state({"configurable": {"thread_id": canonical}})
    context = snapshot.values.get("context")
    return ContextUsage(**context) if context else None


@router.get("/threads/{thread_id}", response_model=list[ThreadMessage])
async def get_thread(thread_id: uuid.UUID, request: Request) -> list[ThreadMessage]:
    """Devuelve los mensajes `human` y `ai` con texto de una conversación (sin tools)."""
    state = request.app.state
    canonical = str(thread_id)
    if not await state.threads.exists(canonical):
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    snapshot = await state.graph.aget_state({"configurable": {"thread_id": canonical}})
    messages: list[ThreadMessage] = []
    for message in snapshot.values.get("messages", []):
        if message.type not in ("human", "ai"):
            continue
        # El resumen automático entra como HumanMessage, pero no lo escribió el usuario.
        if message.additional_kwargs.get("lc_source") == SUMMARY_SOURCE:
            continue
        text = message_text(message)
        if message.type == "ai":
            # El informe deep adjunto es para el modelo; el usuario lo descarga como DOCX.
            text = visible_text(text)
        if text:
            messages.append(ThreadMessage(role=message.type, content=text))
    return messages
