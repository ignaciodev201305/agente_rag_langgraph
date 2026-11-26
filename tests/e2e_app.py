"""App real con modelos fake para el e2e de Playwright: sin red ni claves reales.

Se levanta con `uvicorn tests.e2e_app:app` desde la raíz del repo, como hace
`client/playwright.config.ts`.
"""

import asyncio
import tempfile
from pathlib import Path

from langchain_core.embeddings import DeterministicFakeEmbedding
from langgraph.checkpoint.memory import InMemorySaver

from api.main import create_app
from bootstrap import Resources
from harness.agents.fast import build_fast_agent
from harness.graph import build_graph
from harness.tools import build_tools
from integrations.models import ModelSpec
from persistence.rag.store import DocumentStore
from settings import Settings
from tests.fakes import make_model, text_message

API_KEY = "e2e-test-key"
ANSWER = "Hola, esta es una **respuesta** de prueba."
SPEC = ModelSpec("fake/a", "A", True, 1.0, 1.0)


class _FakeTavily:
    """Tavily falso: nunca devuelve resultados."""

    async def search(self, *args, **kwargs):
        return {"results": []}


def _build():
    root = Path(tempfile.mkdtemp(prefix="agente_e2e_"))
    settings = Settings(
        openrouter_api_key="test",
        tavily_api_key="test",
        api_key=API_KEY,
        allowed_origins=["http://127.0.0.1:5174"],
        docx_dir=root / "docx",
        chroma_dir=root / "chroma",
        data_dir=root,
        checkpoint_path=root / "checkpoints.sqlite",
    )
    embeddings = DeterministicFakeEmbedding(size=16)
    store = DocumentStore(embeddings, str(root / "chroma"))
    tools = build_tools(store, _FakeTavily())
    # Una respuesta por corrida; alcanzan para varias ejecuciones del e2e.
    model = make_model([text_message(ANSWER) for _ in range(30)])
    fast_agent = build_fast_agent(
        model=model,
        fallback_model=model,
        summary_model=model,
        tools=tools,
        checkpointer=False,
        model_specs={"fake/a": SPEC},
    )
    graph = build_graph(
        fast_agent=fast_agent,
        deep_agent=None,
        settings=settings,
        checkpointer=InMemorySaver(),
        deep_semaphore=asyncio.Semaphore(2),
    )
    resources = Resources(
        embeddings=embeddings,
        store=store,
        tavily=_FakeTavily(),
        whitelist={"fake/a": SPEC},
        graph=graph,
    )
    return create_app(settings, resources)


app = _build()
