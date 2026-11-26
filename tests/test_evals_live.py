"""Evals live (cuestan plata): el modo fast cita el archivo y la página de lo que afirma.

No evalúa ruteo: no hay router `auto` (el modo lo elige el request), así que no hay nada
que rutear. Si se agrega el router, la pregunta "¿elige bien el modo?" va en otro eval.
"""

import re
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from tavily import AsyncTavilyClient

from harness.agents.fast import build_fast_agent
from harness.context import AgentContext
from harness.tools import build_tools
from integrations.models import build_chat_model, build_embeddings, build_model_whitelist
from persistence.rag.store import DocumentStore
from settings import Settings
from tests.test_rag import make_pdf

pytestmark = pytest.mark.live

PDF_NAME = "informe_eval.pdf"
COLLECTION = "eval"
# Un dato por página; los textos evitan acentos y paréntesis por el PDF mínimo del test.
PAGES = [
    "La sede de Aurora Labs esta en Rosario.",
    "El plazo de entrega pactado es de 45 dias corridos.",
    "La garantia del equipo cubre 24 meses.",
]
# (pregunta, dato esperado en la respuesta, página donde está)
QUESTIONS = [
    ("¿Dónde está la sede de Aurora Labs?", "rosario", 1),
    ("¿Cuál es el plazo de entrega pactado?", "45", 2),
    ("¿Cuántos meses cubre la garantía del equipo?", "24", 3),
]


def _page_cited(answer: str, page: int) -> bool:
    return bool(re.search(rf"(?:p\.|p[aá]g\w*\.?|page)\s*{page}\b", answer, re.IGNORECASE))


@pytest.mark.parametrize(("question", "fact", "page"), QUESTIONS)
async def test_fast_answer_cites_file_and_page(
    question: str, fact: str, page: int, tmp_path: Path, live_settings: Settings
):
    settings = live_settings
    assert settings.fast_model in build_model_whitelist(settings)

    store = DocumentStore(
        build_embeddings(settings), str(tmp_path / "chroma"), collection_name=COLLECTION
    )
    await store.add_file(str(make_pdf(tmp_path / "tmp.pdf", PAGES)), PDF_NAME)

    fast = build_chat_model(settings, settings.fast_model)
    deep = build_chat_model(settings, settings.deep_model)
    tavily = AsyncTavilyClient(api_key=settings.tavily_api_key.get_secret_value())
    try:
        agent = build_fast_agent(
            model=fast,
            fallback_model=deep,
            summary_model=deep,
            tools=build_tools(store, tavily),
            checkpointer=InMemorySaver(),
            max_tool_calls=settings.fast_max_tool_calls,
        )
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": question}]},
            config={"configurable": {"thread_id": "eval"}},
            context=AgentContext(collection=COLLECTION, available_sources=(PDF_NAME,)),
        )
    finally:
        await tavily.close()

    answer = result["messages"][-1].text
    assert fact in answer.lower()
    assert PDF_NAME in answer
    assert _page_cited(answer, page), f"no cita la página {page}: {answer}"
