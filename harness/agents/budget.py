"""Presupuesto de una corrida (tokens, búsquedas, tool calls y USD) y su middleware."""

import logging
import threading
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, hook_config
from langchain.agents.middleware.types import ExtendedModelResponse, ModelResponse
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import LLMResult
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from integrations.models import ModelSpec, estimate_cost_usd
from settings import Settings

logger = logging.getLogger(__name__)

SEARCH_TOOL = "buscar_web"
TASK_TOOL = "task"
WRITER_NAME = "redactor"
BLOCKED_PREFIX = "Presupuesto agotado:"


@dataclass
class RunBudget:
    """Topes opcionales y contadores de una corrida; sin topes solo cuenta."""

    max_tokens: int | None = None
    max_searches: int | None = None
    max_tool_calls: int | None = None
    max_usd: float | None = None

    input_tokens: int = 0
    output_tokens: int = 0
    searches: int = 0
    tool_calls: int = 0
    cost_usd: float = 0.0

    truncated: bool = False
    exhausted_reason: str | None = None
    writer_exempted: bool = False

    # Pico de tokens de entrada del agente que responde (lo que ocupó su ventana) y el
    # modelo de esa llamada; lo registra solo el BudgetMiddleware con `track_context`.
    context_tokens: int = 0
    context_model: str | None = None

    # Las tools sync pueden correr en hilos distintos; el lock protege los contadores.
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @classmethod
    def from_settings(cls, settings: Settings) -> "RunBudget":
        """Crea el presupuesto con los topes del modo deep."""
        return cls(
            max_tokens=settings.deep_max_tokens,
            max_searches=settings.deep_max_searches,
            max_tool_calls=settings.deep_max_tool_calls,
            max_usd=settings.deep_max_usd,
        )

    @property
    def tokens(self) -> int:
        """Tokens acumulados (entrada más salida)."""
        return self.input_tokens + self.output_tokens

    def record_model_usage(
        self, spec: ModelSpec | None, usage_metadata: Mapping[str, Any] | None
    ) -> None:
        """Suma los tokens de una llamada al modelo y su costo (0 si el modelo no se conoce)."""
        if not usage_metadata:
            return
        tokens_in = int(usage_metadata.get("input_tokens") or 0)
        tokens_out = int(usage_metadata.get("output_tokens") or 0)
        with self._lock:
            self.input_tokens += tokens_in
            self.output_tokens += tokens_out
            if spec is not None:
                self.cost_usd += estimate_cost_usd(spec, tokens_in, tokens_out)

    def record_context(self, tokens: int, model: str | None) -> None:
        """Guarda el pico de tokens de entrada del agente que responde."""
        with self._lock:
            if tokens >= self.context_tokens:
                self.context_tokens = tokens
                self.context_model = model

    def _record(self, name: str) -> None:
        # Cada tool call se cuenta una sola vez: la registra el middleware del agente que la
        # ejecuta (el padre cuenta `task`; el subagente, sus propias tools).
        self.tool_calls += 1
        if name == SEARCH_TOOL:
            self.searches += 1

    def reserve_tool_call(self, name: str, args: Mapping[str, Any] | None = None) -> str | None:
        """Registra la tool call o, si pasaría un tope, devuelve el motivo sin registrarla.

        El primer `task` al redactor queda exento de los topes de tool calls y búsquedas
        (igual cuenta), para que siempre se pueda producir el informe.
        """
        with self._lock:
            if (
                name == TASK_TOOL
                and (args or {}).get("subagent_type") == WRITER_NAME
                and not self.writer_exempted
            ):
                self.writer_exempted = True
                self._record(name)
                return None
            reason = self._tool_reason(name)
            if reason is None:
                self._record(name)
            return reason

    def _tool_reason(self, name: str) -> str | None:
        if self.max_tool_calls is not None and self.tool_calls + 1 > self.max_tool_calls:
            return f"se alcanzó el tope de {self.max_tool_calls} llamadas a herramientas"
        if (
            name == SEARCH_TOOL
            and self.max_searches is not None
            and self.searches + 1 > self.max_searches
        ):
            return f"se alcanzó el tope de {self.max_searches} búsquedas web"
        return None

    def check(self, *, calls: bool = True) -> str | None:
        """Devuelve el motivo si algún tope se alcanzó, o None.

        Con `calls=False` solo mira tokens y USD: los topes de tool calls y búsquedas se
        aplican al pedir cada tool, no antes de cada llamada al modelo.
        """
        if self.max_tokens is not None and self.tokens >= self.max_tokens:
            return f"se alcanzó el tope de {self.max_tokens} tokens"
        if self.max_usd is not None and self.cost_usd >= self.max_usd:
            return f"se alcanzó el tope de {self.max_usd:.2f} USD"
        if calls:
            if self.max_tool_calls is not None and self.tool_calls >= self.max_tool_calls:
                return f"se alcanzó el tope de {self.max_tool_calls} llamadas a herramientas"
            if self.max_searches is not None and self.searches >= self.max_searches:
                return f"se alcanzó el tope de {self.max_searches} búsquedas web"
        return None

    def mark_truncated(self, reason: str) -> None:
        """Marca la corrida como truncada, conservando el primer motivo."""
        self.truncated = True
        if self.exhausted_reason is None:
            self.exhausted_reason = reason

    def usage(self) -> dict[str, Any]:
        """Resumen de consumo para la respuesta de la API."""
        return {
            "tokens": self.tokens,
            "searches": self.searches,
            "tool_calls": self.tool_calls,
            "cost_usd": round(self.cost_usd, 6),
        }


# Las ContextVar se copian a las tasks de asyncio creadas dentro de la corrida, así que
# los subagentes (que corren en tasks hijas) ven el mismo objeto que el orquestador.
current_budget: ContextVar[RunBudget | None] = ContextVar("current_budget", default=None)
# Marca que la llamada al modelo en curso la registra BudgetMiddleware (evita contarla dos veces).
_counted_by_middleware: ContextVar[bool] = ContextVar("_counted_by_middleware", default=False)


@contextmanager
def use_budget(budget: RunBudget) -> Iterator[RunBudget]:
    """Activa el presupuesto durante la corrida y lo restaura al salir."""
    token = current_budget.set(budget)
    try:
        yield budget
    finally:
        current_budget.reset(token)


def _ai_messages(result: Any) -> list[AIMessage]:
    """Extrae los AIMessage de lo que devuelve el handler del modelo."""
    if isinstance(result, ExtendedModelResponse):
        result = result.model_response
    if isinstance(result, AIMessage):
        return [result]
    return [m for m in getattr(result, "result", []) if isinstance(m, AIMessage)]


def _estimate_tokens(messages: list[Any]) -> int:
    """Estima tokens como caracteres // 4 sobre el texto y los argumentos de tool calls."""
    chars = 0
    for message in messages:
        if message is None:
            continue
        chars += len(message.text)
        for call in getattr(message, "tool_calls", None) or []:
            chars += len(str(call["args"]))
    return chars // 4


def _last_round_blocked(messages: list[Any]) -> bool:
    """Indica si todos los ToolMessage posteriores al último AIMessage fueron bloqueados."""
    trailing: list[ToolMessage] = []
    for message in reversed(messages):
        if isinstance(message, ToolMessage):
            trailing.append(message)
        else:
            break
    return bool(trailing) and all(
        m.status == "error" and m.text.startswith(BLOCKED_PREFIX) for m in trailing
    )


class ModelUsageCallback(BaseCallbackHandler):
    """Cuenta en el `RunBudget` activo las llamadas al modelo que no pasan por el middleware.

    Los resúmenes automáticos (SummarizationMiddleware en fast; el de deepagents en el
    orquestador y los subagentes) llaman al modelo desde un hook, por fuera de
    `wrap_model_call`. Este callback va en cada chat model; si la llamada ya la registra
    `BudgetMiddleware`, no hace nada.
    """

    # Corre en el mismo contexto que la llamada: así ve `current_budget` y la marca.
    run_inline = True

    def __init__(self, spec: ModelSpec | None) -> None:
        super().__init__()
        self._spec = spec

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        """Suma el usage de la respuesta si hay presupuesto activo y no lo cuenta el middleware."""
        budget = current_budget.get()
        if budget is None or _counted_by_middleware.get():
            return
        for generations in response.generations:
            for generation in generations:
                message = getattr(generation, "message", None)
                usage = getattr(message, "usage_metadata", None)
                if not usage:
                    usage = {"input_tokens": 0, "output_tokens": len(generation.text) // 4}
                budget.record_model_usage(self._spec, usage)


class BudgetMiddleware(AgentMiddleware):
    """Cuenta consumo y aplica los topes del `RunBudget` activo (passthrough si no hay).

    Cada agente (orquestador y cada subagente) necesita su propia instancia, porque los
    subagentes no heredan el middleware del padre; el presupuesto sí es compartido vía
    `current_budget`. Las llamadas que hacen otros middleware desde sus hooks (el resumen
    automático) las cuenta `ModelUsageCallback`.
    """

    def __init__(
        self, model_specs: Mapping[str, ModelSpec] | None = None, *, track_context: bool = False
    ) -> None:
        super().__init__()
        self._specs = dict(model_specs or {})
        # Solo el agente que responde al usuario (fast u orquestador deep) mide su contexto.
        self._track_context = track_context

    def _spec_for(self, request: ModelRequest, message: AIMessage) -> ModelSpec | None:
        """Busca el spec por el modelo que respondió (puede ser el fallback) o el del request."""
        meta = message.response_metadata
        served = meta.get("model_name") or meta.get("model")
        if served in self._specs:
            return self._specs[served]
        model = request.model
        return self._specs.get(getattr(model, "model_name", None) or getattr(model, "model", ""))

    def _record(self, budget: RunBudget, request: ModelRequest, result: Any) -> None:
        for message in _ai_messages(result):
            usage = message.usage_metadata
            if not usage:
                # Sin usage del proveedor se estima, para que el tope no quede ciego.
                logger.warning("La respuesta del modelo no trae usage_metadata; se estiman tokens")
                usage = {
                    "input_tokens": _estimate_tokens(
                        [request.system_message, *request.messages]  # type: ignore[list-item]
                    ),
                    "output_tokens": _estimate_tokens([message]),
                }
            spec = self._spec_for(request, message)
            budget.record_model_usage(spec, usage)
            if self._track_context:
                tokens_in = int(usage.get("input_tokens") or 0)
                budget.record_context(tokens_in, spec.id if spec else None)

    @staticmethod
    def _stop_update(budget: RunBudget, state: Any) -> dict[str, Any] | None:
        """Si hay un tope alcanzado, marca truncated y devuelve el salto a `end`.

        También corta si la última ronda de tools fue bloqueada entera por presupuesto:
        evita que el modelo siga pidiendo tools que nunca se ejecutan.
        """
        reason = budget.check(calls=False)
        if reason is None and _last_round_blocked(state.get("messages", [])):
            reason = budget.exhausted_reason or "se agotaron las herramientas disponibles"
        if reason is None:
            return None
        budget.mark_truncated(reason)
        logger.warning("Presupuesto agotado: %s", reason)
        text = f"Se agotó el presupuesto de la corrida ({reason}); esta es una respuesta parcial."
        return {"jump_to": "end", "messages": [AIMessage(content=text)]}

    @staticmethod
    def _gate(request: ToolCallRequest) -> ToolMessage | None:
        """Reserva la tool call; si pasaría un tope devuelve el ToolMessage de error."""
        budget = current_budget.get()
        if budget is None:
            return None
        call = request.tool_call
        reason = budget.reserve_tool_call(call["name"], call.get("args"))
        if reason is None:
            return None
        budget.mark_truncated(reason)
        return ToolMessage(
            content=f"{BLOCKED_PREFIX} {reason}. No se ejecutó la herramienta.",
            tool_call_id=call["id"],
            name=call["name"],
            status="error",
        )

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """Corta antes de la próxima llamada al modelo si se pasó el tope de tokens o USD."""
        budget = current_budget.get()
        return self._stop_update(budget, state) if budget is not None else None

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """Versión async de `before_model`."""
        return self.before_model(state, runtime)

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> Any:
        """Llama al modelo y registra tokens y costo."""
        token = _counted_by_middleware.set(True)
        try:
            result = handler(request)
        finally:
            _counted_by_middleware.reset(token)
        if (budget := current_budget.get()) is not None:
            self._record(budget, request, result)
        return result

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ) -> Any:
        """Versión async de `wrap_model_call`."""
        token = _counted_by_middleware.set(True)
        try:
            result = await handler(request)
        finally:
            _counted_by_middleware.reset(token)
        if (budget := current_budget.get()) is not None:
            self._record(budget, request, result)
        return result

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        """Registra la tool call o, si pasaría un tope, la bloquea sin ejecutarla."""
        return self._gate(request) or handler(request)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        """Versión async de `wrap_tool_call`."""
        return self._gate(request) or await handler(request)
