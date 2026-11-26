"""Tests del presupuesto de corrida y de su middleware (sin red)."""

import asyncio
import logging

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from harness.agents.budget import BudgetMiddleware, RunBudget, current_budget, use_budget
from integrations.models import ModelSpec
from settings import get_settings
from tests.fakes import FakeToolChatModel, make_model, text_message, tool_call_message

SPEC = ModelSpec("fake/m", "Fake", True, input_usd_per_m=1.0, output_usd_per_m=2.0)


class NamedFake(FakeToolChatModel):
    """Fake con `model_name`, como ChatOpenAI."""

    model_name: str = "fake/m"


def _named(responses):
    return NamedFake(messages=iter(responses), received=[])


@tool
def buscar_web(consulta: str) -> str:
    """Busca en la web."""
    return f"web:{consulta}"


@tool
def otra(consulta: str) -> str:
    """Otra tool."""
    return f"otra:{consulta}"


def _agent(model, budget_specs=None):
    return create_agent(
        model,
        tools=[buscar_web, otra],
        middleware=[BudgetMiddleware(budget_specs or {"fake/m": SPEC})],
    )


def _ask() -> dict:
    return {"messages": [{"role": "user", "content": "hola"}]}


def test_record_model_usage_costs_with_spec_prices():
    budget = RunBudget()
    usage = {"input_tokens": 1_000_000, "output_tokens": 500_000, "total_tokens": 1_500_000}
    budget.record_model_usage(SPEC, usage)
    assert budget.tokens == 1_500_000
    assert budget.cost_usd == 2.0  # 1M * 1.0 + 0.5M * 2.0
    budget.record_model_usage(None, {"input_tokens": 10, "output_tokens": 5})
    assert budget.cost_usd == 2.0
    budget.record_model_usage(SPEC, None)
    assert budget.tokens == 1_500_015


def test_reserve_tool_call_counts_searches_only_for_buscar_web():
    budget = RunBudget()
    budget.reserve_tool_call("buscar_web")
    budget.reserve_tool_call("buscar_documentos")
    assert (budget.tool_calls, budget.searches) == (2, 1)


def test_check_each_limit():
    assert RunBudget().check() is None
    assert "tokens" in RunBudget(max_tokens=10, input_tokens=6, output_tokens=4).check()
    assert "USD" in RunBudget(max_usd=0.5, cost_usd=0.5).check()
    assert "herramientas" in RunBudget(max_tool_calls=2, tool_calls=2).check()
    assert "búsquedas" in RunBudget(max_searches=1, searches=1).check()
    # Con calls=False los topes de tools no cortan el modelo.
    assert RunBudget(max_tool_calls=2, tool_calls=2).check(calls=False) is None
    assert RunBudget(max_tokens=1, input_tokens=1).check(calls=False) is not None


def test_usage_and_from_settings():
    budget = RunBudget.from_settings(get_settings())
    assert (budget.max_tokens, budget.max_searches) == (400_000, 12)
    assert (budget.max_tool_calls, budget.max_usd) == (40, 0.5)
    budget.reserve_tool_call("buscar_web")
    budget.record_model_usage(SPEC, {"input_tokens": 100, "output_tokens": 50})
    assert budget.usage() == {"tokens": 150, "searches": 1, "tool_calls": 1, "cost_usd": 0.0002}


def test_mark_truncated_keeps_first_reason():
    budget = RunBudget()
    budget.mark_truncated("a")
    budget.mark_truncated("b")
    assert (budget.truncated, budget.exhausted_reason) == (True, "a")


def test_use_budget_sets_and_resets():
    assert current_budget.get() is None
    with use_budget(RunBudget()) as budget:
        assert current_budget.get() is budget
    assert current_budget.get() is None


async def test_counts_usage_and_cost_from_model_name():
    model = _named(
        [tool_call_message("buscar_web", {"consulta": "x"}, "c1"), text_message("listo")]
    )
    with use_budget(RunBudget()) as budget:
        await _agent(model).ainvoke(_ask())
    assert budget.usage()["tokens"] == 30
    assert budget.tool_calls == 1 and budget.searches == 1
    assert budget.cost_usd > 0
    assert not budget.truncated


async def test_tool_call_limit_blocks_next_tool_without_running_it():
    calls: list[str] = []

    @tool
    def contada(consulta: str) -> str:
        """Tool que registra su ejecución."""
        calls.append(consulta)
        return "ok"

    model = _named(
        [
            tool_call_message("contada", {"consulta": "uno"}, "c1"),
            tool_call_message("contada", {"consulta": "dos"}, "c2"),
            text_message("fin"),
        ]
    )
    agent = create_agent(model, tools=[contada], middleware=[BudgetMiddleware({"fake/m": SPEC})])
    with use_budget(RunBudget(max_tool_calls=1)) as budget:
        result = await agent.ainvoke(_ask())
    assert calls == ["uno"]
    tool_messages = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_messages] == ["c1", "c2"]
    assert tool_messages[1].status == "error"
    assert tool_messages[1].content.startswith("Presupuesto agotado:")
    assert budget.truncated and budget.tool_calls == 1
    # La ronda bloqueada corta la corrida: no hay una tercera llamada al modelo.
    assert len(model.received) == 2


async def test_token_limit_jumps_to_end_before_next_model_call():
    model = _named(
        [tool_call_message("buscar_web", {"consulta": "x"}, "c1"), text_message("nunca")]
    )
    with use_budget(RunBudget(max_tokens=15)) as budget:
        result = await _agent(model).ainvoke(_ask())
    last = result["messages"][-1]
    assert "Se agotó el presupuesto" in last.content
    assert len(model.received) == 1  # la segunda llamada al modelo no ocurrió
    assert budget.truncated and "tokens" in budget.exhausted_reason


async def test_search_limit_counts_only_buscar_web():
    model = _named(
        [
            tool_call_message("otra", {"consulta": "a"}, "c1"),
            tool_call_message("otra", {"consulta": "b"}, "c2"),
            tool_call_message("buscar_web", {"consulta": "x"}, "c3"),
            tool_call_message("buscar_web", {"consulta": "y"}, "c4"),
            text_message("fin"),
        ]
    )
    with use_budget(RunBudget(max_searches=1)) as budget:
        result = await _agent(model).ainvoke(_ask())
    by_id = {m.tool_call_id: m for m in result["messages"] if isinstance(m, ToolMessage)}
    assert by_id["c1"].content == "otra:a" and by_id["c2"].content == "otra:b"
    assert by_id["c3"].content == "web:x"
    assert by_id["c4"].status == "error" and "búsquedas" in by_id["c4"].content
    assert (budget.searches, budget.tool_calls) == (1, 3)
    assert budget.truncated
    assert "Se agotó" in result["messages"][-1].content


async def test_without_budget_is_passthrough():
    model = _named(
        [tool_call_message("buscar_web", {"consulta": "x"}, "c1"), text_message("listo")]
    )
    result = await _agent(model).ainvoke(_ask())
    assert result["messages"][-1].content == "listo"
    assert current_budget.get() is None


def test_sync_invoke_also_counts():
    model = make_model(
        [tool_call_message("buscar_web", {"consulta": "x"}, "c1"), text_message("listo")]
    )
    with use_budget(RunBudget(max_tool_calls=5)) as budget:
        _agent(model).invoke(_ask())
    assert (budget.tool_calls, budget.tokens) == (1, 30)


async def test_context_var_reaches_asyncio_child_tasks():
    seen: list[RunBudget | None] = []

    async def child() -> None:
        seen.append(current_budget.get())

    with use_budget(RunBudget()) as budget:
        await asyncio.create_task(child())
    assert seen == [budget]


async def test_model_asking_for_tools_forever_stops_without_hitting_token_cap():
    def endless():
        n = 0
        while True:
            n += 1
            yield tool_call_message("otra", {"consulta": str(n)}, f"c{n}")

    model = NamedFake(messages=endless(), received=[])
    with use_budget(RunBudget(max_tool_calls=2, max_tokens=1_000_000)) as budget:
        result = await _agent(model).ainvoke(_ask())
    assert budget.tool_calls == 2
    assert budget.tokens < 1_000  # cortó por la ronda bloqueada, no por tokens
    assert budget.truncated and "herramientas" in budget.exhausted_reason
    assert "Se agotó el presupuesto" in result["messages"][-1].content


async def test_missing_usage_metadata_is_estimated_and_warned(caplog):
    model = _named([AIMessage(content="x" * 400)])
    with caplog.at_level(logging.WARNING, logger="harness.agents.budget"):
        with use_budget(RunBudget()) as budget:
            await _agent(model).ainvoke({"messages": [{"role": "user", "content": "y" * 80}]})
    assert "usage_metadata" in caplog.text
    assert budget.output_tokens == 100
    assert budget.input_tokens == 20
    assert budget.cost_usd > 0


def test_writer_task_is_exempt_once_from_tool_caps():
    budget = RunBudget(max_tool_calls=1, max_searches=0)
    assert budget.reserve_tool_call("task", {"subagent_type": "investigador_docs"}) is None
    assert budget.reserve_tool_call("task", {"subagent_type": "investigador_web"}) is not None
    assert budget.reserve_tool_call("task", {"subagent_type": "redactor"}) is None
    assert budget.reserve_tool_call("task", {"subagent_type": "redactor"}) is not None
    assert budget.tool_calls == 2  # el exento igual cuenta


async def test_usage_callback_counts_calls_outside_the_middleware():
    from langchain_core.messages import HumanMessage

    from harness.agents.budget import ModelUsageCallback, _counted_by_middleware

    spec = ModelSpec("fake/s", "S", True, 1.0, 2.0)
    model = make_model([text_message("resumen"), text_message("otro")])
    model.callbacks = [ModelUsageCallback(spec)]
    budget = RunBudget()
    with use_budget(budget):
        # Como el resumen automático: una llamada directa, por fuera de wrap_model_call.
        await model.ainvoke([HumanMessage("resumí")])
        assert budget.tokens == 15
        # Dentro del middleware no se cuenta de nuevo.
        token = _counted_by_middleware.set(True)
        try:
            await model.ainvoke([HumanMessage("otra")])
        finally:
            _counted_by_middleware.reset(token)
    assert budget.tokens == 15
    assert budget.cost_usd > 0
