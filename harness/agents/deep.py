"""Agente deep: orquestador con subagentes y presupuesto. Único módulo que importa `deepagents`."""

import logging
from collections.abc import Sequence

from deepagents import SubAgent, create_deep_agent
from deepagents.backends import StateBackend
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain.agents.middleware import TodoListMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.types import Checkpointer
from pydantic import ValidationError

from harness.agents.budget import BudgetMiddleware
from harness.agents.fast import (
    DEFAULT_CONTEXT_WINDOW,
    SUMMARY_KEEP_MESSAGES,
    summary_trigger_tokens,
)
from harness.context import AgentContext
from harness.prompts import load_prompt
from integrations.models import ModelSpec
from schemas import DocumentModel

logger = logging.getLogger(__name__)

TASK_TOOL = "task"
WRITER_NAME = "redactor"

WEB_DESCRIPTION = (
    "Busca en la web con buscar_web y devuelve hallazgos con su URL. "
    "Usalo para datos actuales o externos a los documentos."
)
DOCS_DESCRIPTION = (
    "Busca en los PDF y DOCX del usuario con buscar_documentos y devuelve hallazgos "
    "con archivo y página. Usalo primero, antes que la web."
)
WRITER_DESCRIPTION = (
    "Redacta un informe DOCX (título, objetivo y secciones) a partir de los hallazgos que se "
    "le pasen. Usalo solo si el usuario pidió un informe, documento o DOCX. No busca "
    "información: pasale todo el material y sus fuentes."
)
# deepagents agrega por defecto un subagente con este nombre y su propio middleware, sin el
# presupuesto; declararlo acá lo reemplaza por uno que sí lo lleva.
GENERAL_PURPOSE_NAME = "general-purpose"
GENERAL_PURPOSE_DESCRIPTION = (
    "Asistente auxiliar sin herramientas de búsqueda. Normalmente no hace falta: "
    "delegá en los investigadores y en el redactor."
)


def _by_name(tools: Sequence[BaseTool], name: str) -> BaseTool:
    """Devuelve la tool con ese nombre."""
    for tool in tools:
        if tool.name == name:
            return tool
    raise ValueError(f"Falta la tool {name}")


def build_deep_agent(
    *,
    orchestrator_model: BaseChatModel,
    researcher_model: BaseChatModel,
    writer_model: BaseChatModel,
    tools: Sequence[BaseTool],
    model_specs: dict[str, ModelSpec],
    checkpointer: Checkpointer | None = None,
    context_window: int = DEFAULT_CONTEXT_WINDOW,
):
    """Construye el agente deep: orquestador que delega en investigadores y redactor.

    `tools` son `buscar_documentos` y `buscar_web`; solo las reciben los investigadores.
    Los subagentes no heredan el middleware del padre, así que cada uno lleva su propio
    `BudgetMiddleware` (el presupuesto compartido sale de `current_budget`); por eso también
    se declara el subagente `general-purpose`: si no, la librería agrega uno sin él. El `context`
    de la corrida sí llega a los subagentes (deepagents hereda el runtime del padre), pero
    `buscar_documentos` tolera `context=None` por si eso cambia. Lo verifica
    `test_docs_tool_in_subagent_runs_and_receives_context`.
    """

    def budget() -> BudgetMiddleware:
        return BudgetMiddleware(model_specs)

    subagents: list[SubAgent] = [
        {
            "name": "investigador_web",
            "description": WEB_DESCRIPTION,
            "system_prompt": load_prompt("investigador_web"),
            "tools": [_by_name(tools, "buscar_web")],
            "model": researcher_model,
            "middleware": [budget()],
        },
        {
            "name": "investigador_docs",
            "description": DOCS_DESCRIPTION,
            "system_prompt": load_prompt("investigador_docs"),
            "tools": [_by_name(tools, "buscar_documentos")],
            "model": researcher_model,
            "middleware": [budget()],
        },
        {
            "name": WRITER_NAME,
            "description": WRITER_DESCRIPTION,
            "system_prompt": load_prompt("redactor"),
            "tools": [],
            "model": writer_model,
            "middleware": [budget()],
            "response_format": DocumentModel,
        },
        {
            "name": GENERAL_PURPOSE_NAME,
            "description": GENERAL_PURPOSE_DESCRIPTION,
            "system_prompt": load_prompt("general_purpose"),
            "tools": [],
            "model": orchestrator_model,
            "middleware": [budget()],
        },
    ]
    backend = StateBackend()
    # Reemplaza (por nombre) al resumen por defecto de deepagents: mismo criterio que el modo
    # rápido (85 % de la ventana efectiva, últimos mensajes textuales, sin recorte y con el
    # prompt propio). El subagente general-purpose también lo hereda.
    summarization = SummarizationMiddleware(
        orchestrator_model,
        backend=backend,
        trigger=("tokens", summary_trigger_tokens(context_window)),
        keep=("messages", SUMMARY_KEEP_MESSAGES),
        summary_prompt=load_prompt("summary"),
        trim_tokens_to_summarize=None,
    )
    return create_deep_agent(
        model=orchestrator_model,
        tools=[],
        system_prompt=load_prompt("deep"),
        middleware=[
            BudgetMiddleware(model_specs, track_context=True),
            TodoListMiddleware(),
            summarization,
        ],
        subagents=subagents,
        backend=backend,
        context_schema=AgentContext,
        checkpointer=checkpointer,
        name="deep_agent",
    )


def extract_document_model(messages: Sequence[AnyMessage]) -> DocumentModel | None:
    """Devuelve el DocumentModel del último `task` al redactor, o None si no hay o no valida.

    El `structured_response` del redactor llega al orquestador como JSON en el contenido
    del ToolMessage de `task`; el orquestador no tiene `response_format` propio.
    """
    writer_calls: set[str] = set()
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call["name"] == TASK_TOOL and call["args"].get("subagent_type") == WRITER_NAME:
                    writer_calls.add(call["id"] or "")
    for message in reversed(messages):
        if isinstance(message, ToolMessage) and message.tool_call_id in writer_calls:
            try:
                return DocumentModel.model_validate_json(message.text)
            except ValidationError:
                logger.warning("La salida del redactor no es un DocumentModel válido")
                return None
    return None
