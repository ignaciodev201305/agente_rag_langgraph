"""Preparación, resultado y registro de los turnos de chat."""

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from harness.context import AgentContext
from harness.graph import CITATIONS_KEY, visible_text
from integrations.models import ModelSpec
from persistence.rag.store import DocumentStore
from persistence.threads import ThreadIndex
from schemas import ChatRequest, Citation, TurnResult, Usage

logger = logging.getLogger(__name__)


class ModelNotAllowed(Exception):
    pass


class SourcesNotAvailable(Exception):
    """Alguno de los archivos elegidos para el turno no está indexado en el hilo."""

    def __init__(self, missing: list[str]) -> None:
        self.missing = missing
        super().__init__(", ".join(missing))


class DailyBudgetExceeded(Exception):
    pass


@dataclass
class ChatService:
    threads: ThreadIndex
    store: DocumentStore
    whitelist: dict[str, ModelSpec]
    daily_max_usd: float
    fast_max_usd: float
    deep_max_usd: float

    async def prepare(self, body: ChatRequest) -> tuple[dict, dict, AgentContext, str]:
        if body.model is not None and body.model not in self.whitelist:
            raise ModelNotAllowed("Modelo no permitido")
        thread_id = body.thread_id or str(uuid.uuid4())
        indexed = tuple(await self.store.list_sources(thread_id))
        # None (u omitido) deja el turno sin filtro: se consultan todos los archivos del hilo.
        selected = tuple(body.sources) if body.sources is not None else None
        if selected is not None:
            indexed_names = set(indexed)
            missing = [source for source in selected if source not in indexed_names]
            if missing:
                raise SourcesNotAvailable(missing)
        context = AgentContext(
            thread_id=thread_id,
            # El prompt lista solo el alcance del turno: el subconjunto, o todos.
            available_sources=selected if selected is not None else indexed,
            selected_sources=selected,
            model_id=body.model if body.mode == "fast" else None,
        )
        config = {"configurable": {"thread_id": thread_id}}
        graph_input = {"messages": [HumanMessage(body.query)], "mode": body.mode}
        estimate = self.fast_max_usd if body.mode == "fast" else self.deep_max_usd
        reservation_id = await self.threads.reserve_spend(estimate, self.daily_max_usd)
        if reservation_id is None:
            raise DailyBudgetExceeded(
                f"Se alcanzó el tope de gasto diario (US$ {self.daily_max_usd:.2f}). "
                "Se reinicia a las 00:00 UTC."
            )
        return graph_input, config, context, reservation_id


async def record_turn(
    threads: ThreadIndex, thread_id: str, query: str, result: TurnResult, reservation_id: str
) -> None:
    await threads.settle_spend(reservation_id, result.usage.cost_usd)
    await threads.touch(thread_id, query)


def message_text(message: AnyMessage) -> str:
    """Texto de un mensaje, leído de sus `content_blocks`."""
    return "".join(
        block["text"] for block in message.content_blocks if block["type"] == "text"
    ).strip()


def _usage_from(values: dict[str, Any]) -> Usage:
    """Usage del estado, con ceros si el turno no lo dejó."""
    return Usage(**(values.get("usage") or {}))


def message_citations(message: AnyMessage) -> list[Citation]:
    """Citas guardadas con la respuesta de un turno (vacías si no hubo búsqueda documental).

    Viajan en `additional_kwargs` del AIMessage, así que sobreviven al reload del hilo con la
    `doc_version` con la que se recuperó cada pasaje.
    """
    raw = message.additional_kwargs.get(CITATIONS_KEY)
    if not isinstance(raw, list) or not raw:
        return []
    try:
        return [Citation.model_validate(item) for item in raw]
    except (TypeError, ValueError):
        logger.warning("El mensaje trae citas con un formato inválido; se omiten")
        return []


def turn_result(values: dict[str, Any]) -> TurnResult:
    """Resultado del turno tal como quedó persistido: es la fuente de verdad para el cliente.

    `answer` es el texto visible del último AIMessage del estado (sin el informe deep que
    lleva adjunto para el modelo), igual al que devuelve después `GET /api/threads/{id}`.
    Las `citations` salen de ese mismo mensaje, que las conserva al recargar la conversación.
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
        citations=message_citations(last_ai) if last_ai is not None else [],
    )


def log_run(mode: str, query: str, started: float, usage: Usage, truncated: bool) -> None:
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
