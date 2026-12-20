"""Tests del agente deep con modelos falsos, store con embeddings fake y sin red."""

import logging
import re
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from harness.agents.budget import RunBudget, current_budget, use_budget
from harness.agents.deep import build_deep_agent, extract_document_model
from harness.context import AgentContext
from harness.tools import build_tools
from integrations.models import ModelSpec
from persistence.rag.store import DocumentStore
from tests.fakes import FakeToolChatModel, text_message, tool_call_message

ORCH_SPEC = ModelSpec("fake/orq", "Orq", True, 1.0, 2.0)
RES_SPEC = ModelSpec("fake/inv", "Inv", True, 0.5, 1.0)
WRITER_SPEC = ModelSpec("fake/red", "Red", True, 1.0, 2.0)
SPECS = {s.id: s for s in (ORCH_SPEC, RES_SPEC, WRITER_SPEC)}

DOC = {
    "title": "Informe del cielo",
    "objective": "Explicar por qué el cielo es azul.",
    "sections": [
        {"title": "Hallazgos", "paragraphs": [{"text": "El cielo es azul (a.pdf, p. 2)."}]}
    ],
}


class NamedFake(FakeToolChatModel):
    """Fake con `model_name`, como ChatOpenAI."""

    model_name: str = ""


def _fake(name: str, responses: list[AIMessage]) -> NamedFake:
    return NamedFake(messages=iter(responses), received=[], model_name=name)


class _FakeTavily:
    async def search(self, *args, **kwargs):
        return {"results": [{"title": "T", "url": "http://u", "content": "web"}]}


def _tools(tmp_path: Path, collections: list | None = None):
    store = DocumentStore(DeterministicFakeEmbedding(size=16), str(tmp_path / "chroma"))
    if collections is not None:
        original = store.search

        async def spy(query, *, k, collection=None, thread_id=None, sources=None):
            collections.append((collection, sources))
            return await original(
                query, k=k, collection=collection, thread_id=thread_id, sources=sources
            )

        store.search = spy
    store._db().add_documents(
        [Document(page_content="El cielo es azul.", metadata={"source": "a.pdf", "page": 2})]
    )
    return build_tools(store, _FakeTavily())


def _task(subagent: str, call_id: str) -> AIMessage:
    return tool_call_message(
        "task", {"description": f"pedido a {subagent}", "subagent_type": subagent}, call_id
    )


def _writer_output() -> AIMessage:
    # Sin perfil de proveedor el fake usa ToolStrategy: la salida estructurada es una tool
    # call con el nombre del schema.
    return tool_call_message("DocumentModel", DOC, "w1")


def _build(
    tmp_path: Path, orch: list[AIMessage], research: list[AIMessage], writer=None, collections=None
):
    models = {
        "orch": _fake("fake/orq", orch),
        "res": _fake("fake/inv", research),
        "writer": _fake("fake/red", writer or [_writer_output()]),
    }
    agent = build_deep_agent(
        orchestrator_model=models["orch"],
        researcher_model=models["res"],
        writer_model=models["writer"],
        tools=_tools(tmp_path, collections),
        model_specs=SPECS,
    )
    return agent, models


def _ask() -> dict:
    return {"messages": [HumanMessage("Hacé un informe sobre el cielo")]}


async def _run(agent, budget: RunBudget):
    with use_budget(budget):
        return await agent.ainvoke(_ask(), context=AgentContext(collection="documentos"))


def _full_flow(tmp_path: Path, collections: list | None = None):
    return _build(
        tmp_path,
        orch=[
            _task("investigador_docs", "t1"),
            _task("redactor", "t2"),
            text_message("Informe listo."),
        ],
        research=[
            tool_call_message("buscar_documentos", {"consulta": "cielo"}, "d1"),
            text_message("Hallazgo: el cielo es azul (a.pdf, p. 2)."),
        ],
        collections=collections,
    )


async def test_full_flow_returns_document_model_and_shared_budget(tmp_path):
    agent, models = _full_flow(tmp_path)
    budget = RunBudget()
    result = await _run(agent, budget)

    assert result["messages"][-1].content == "Informe listo."
    document = extract_document_model(result["messages"])
    assert document is not None
    assert document.title == "Informe del cielo"
    assert document.sections[0].paragraphs[0].text.startswith("El cielo")

    # Orquestador: 3 llamadas; investigador: 2; redactor: 1. Cada una aporta 15 tokens.
    assert budget.tokens == 6 * 15
    # Tool calls de todos los agentes: 2 `task` + buscar_documentos + la tool de salida
    # estructurada del redactor no pasa por el middleware (la maneja el agente).
    assert budget.tool_calls == 3
    assert budget.searches == 0
    assert not budget.truncated
    # Costo: cada modelo con sus precios (10 in, 5 out por llamada).
    expected = (
        3 * (10 * 1.0 + 5 * 2.0) + 2 * (10 * 0.5 + 5 * 1.0) + 1 * (10 * 1.0 + 5 * 2.0)
    ) / 1_000_000
    assert abs(budget.cost_usd - expected) < 1e-12
    # Los modelos de subagentes recibieron su propio prompt, no el del orquestador.
    assert "investigador de documentos" in str(models["res"].received[0][0].content)
    assert "redactor de informes" in str(models["writer"].received[0][0].content)


async def test_docs_tool_in_subagent_runs_and_receives_context(tmp_path):
    collections: list[tuple[str | None, tuple[str, ...] | None]] = []
    agent, models = _full_flow(tmp_path, collections)
    ctx = AgentContext(collection="mi_coleccion")
    with use_budget(RunBudget()):
        await agent.ainvoke(_ask(), context=ctx)
    # El context de la corrida llega a la tool que corre dentro del subagente.
    assert collections == [("mi_coleccion", None)]
    second_call = models["res"].received[1]
    tool_msgs = [m for m in second_call if isinstance(m, ToolMessage)]
    # La colección elegida está vacía, así que la tool respondió sin fragmentos.
    assert tool_msgs and "No se encontraron" in tool_msgs[0].content


async def test_docs_tool_in_subagent_respects_selected_sources(tmp_path):
    collections: list[tuple[str | None, tuple[str, ...] | None]] = []
    agent, models = _full_flow(tmp_path, collections)
    ctx = AgentContext(
        collection="documentos",
        available_sources=("a.pdf",),
        selected_sources=("a.pdf",),
    )
    with use_budget(RunBudget()):
        await agent.ainvoke(_ask(), context=ctx)
    # El alcance elegido en el turno llega a la búsqueda documental del modo deep.
    assert collections == [("documentos", ("a.pdf",))]
    tool_msgs = [m for m in models["res"].received[1] if isinstance(m, ToolMessage)]
    assert tool_msgs and 'fuente="a.pdf"' in tool_msgs[0].content


async def test_small_budget_truncates_run(tmp_path):
    agent, _ = _full_flow(tmp_path)
    budget = RunBudget(max_tool_calls=1)
    result = await _run(agent, budget)
    assert budget.truncated
    assert "herramientas" in budget.exhausted_reason
    # La búsqueda del subagente se bloqueó, pero el `task` al redactor está exento una vez
    # y el informe igual se produce.
    assert extract_document_model(result["messages"]) is not None
    assert budget.writer_exempted


async def test_token_budget_cuts_orchestrator(tmp_path):
    agent, _ = _full_flow(tmp_path)
    budget = RunBudget(max_tokens=30)
    result = await _run(agent, budget)
    assert budget.truncated and "tokens" in budget.exhausted_reason
    assert "Se agotó el presupuesto" in result["messages"][-1].content


async def test_budget_is_shared_even_with_subagent_task(tmp_path):
    agent, _ = _full_flow(tmp_path)
    assert current_budget.get() is None
    budget = RunBudget()
    await _run(agent, budget)
    assert current_budget.get() is None
    assert budget.tool_calls == 3  # incluye la tool call hecha dentro del subagente


async def test_general_purpose_subagent_is_budgeted(tmp_path):
    # deepagents agrega un subagente "general-purpose" por defecto con su propio middleware;
    # si no se lo reemplaza, sus llamadas al modelo no cuentan para el presupuesto.
    agent, models = _build(
        tmp_path,
        orch=[
            _task("general-purpose", "g1"),
            text_message("hecho por el genérico"),
            text_message("Listo."),
        ],
        research=[],
    )
    budget = RunBudget()
    await _run(agent, budget)
    # El genérico usa el modelo del orquestador: las 3 llamadas aportan 15 tokens cada una.
    assert len(models["orch"].received) == 3
    assert budget.tokens == 3 * 15


def test_extract_document_model_edge_cases(caplog):
    call = AIMessage(
        content="",
        tool_calls=[
            {"name": "task", "args": {"subagent_type": "redactor"}, "id": "x", "type": "tool_call"},
            {
                "name": "task",
                "args": {"subagent_type": "investigador_web"},
                "id": "y",
                "type": "tool_call",
            },
        ],
    )
    assert extract_document_model([]) is None
    other = ToolMessage("{}", tool_call_id="y")
    assert extract_document_model([call, other]) is None
    bad = ToolMessage("no es json", tool_call_id="x")
    with caplog.at_level(logging.WARNING):
        assert extract_document_model([call, bad]) is None
    assert "DocumentModel" in caplog.text
    good = ToolMessage(re.sub(r"\s+", " ", __import__("json").dumps(DOC)), tool_call_id="x")
    assert extract_document_model([call, good]).title == "Informe del cielo"


def test_only_deep_module_imports_deepagents():
    root = Path(__file__).parent.parent
    backend_dirs = ("api", "app", "harness", "integrations", "persistence", "services")
    modules = [*root.glob("*.py")]
    for directory in backend_dirs:
        modules.extend((root / directory).rglob("*.py"))
    offenders = [
        p.relative_to(root).as_posix()
        for p in modules
        if re.search(r"^\s*(from|import)\s+deepagents", p.read_text(encoding="utf-8"), re.M)
    ]
    assert offenders == ["harness/agents/deep.py"]


def test_deep_summarization_uses_effective_window(tmp_path, monkeypatch):
    import harness.agents.deep as deep_module
    from harness.prompts import load_prompt

    captured: dict = {}
    original = deep_module.SummarizationMiddleware

    def spy(*args, **kwargs):
        captured.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(deep_module, "SummarizationMiddleware", spy)
    _build(tmp_path, orch=[text_message("x")], research=[])  # default: 200k
    # Mismo criterio que el modo rápido: 85 % de la ventana, últimos 20 mensajes textuales,
    # sin recortar lo que se resume y con el prompt propio.
    assert captured["trigger"] == ("tokens", 170_000)
    assert captured["keep"] == ("messages", 20)
    assert captured["trim_tokens_to_summarize"] is None
    assert captured["summary_prompt"] == load_prompt("summary")


def test_summary_prompt_formats_and_keeps_sources():
    from harness.agents.fast import summary_trigger_tokens
    from harness.prompts import load_prompt

    assert summary_trigger_tokens(200_000) == 170_000
    prompt = load_prompt("summary")
    # Lo usan LangChain y deepagents con `.format(messages=...)`: solo ese placeholder.
    assert "fuente" in prompt.format(messages="historial")
