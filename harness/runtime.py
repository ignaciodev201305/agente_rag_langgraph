"""Operaciones de ejecución y lectura del grafo compilado."""

from typing import Any

from harness.context import AgentContext


async def invoke_turn(graph: Any, graph_input: dict, config: dict, context: AgentContext) -> dict:
    result = await graph.ainvoke(graph_input, config, context=context, version="v2")
    return result.value


def stream_turn(graph: Any, graph_input: dict, config: dict, context: AgentContext):
    return graph.astream(
        graph_input,
        config,
        context=context,
        stream_mode=["updates", "messages", "custom"],
        subgraphs=True,
        version="v2",
    )


async def read_state(graph: Any, config: dict) -> dict:
    snapshot = await graph.aget_state(config)
    return snapshot.values
