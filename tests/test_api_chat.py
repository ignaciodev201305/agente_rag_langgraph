"""Tests de `/api/chat` y `/api/threads` con la app real, grafo con fakes y sin red."""

import asyncio
import json
import uuid
from contextlib import contextmanager
from pathlib import Path

import aiosqlite
import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from api.main import create_app
from api.routes_chat import StreamTranslator
from bootstrap import Resources
from harness.agents.deep import build_deep_agent
from harness.agents.fast import build_fast_agent
from harness.graph import build_graph
from harness.tools import build_tools
from integrations.models import ModelSpec
from persistence.rag.store import DocumentStore
from settings import Settings
from tests.fakes import FailingChatModel, make_model, text_message, tool_call_message
from tests.test_deep_agent import DOC, SPECS, _fake, _task, _writer_output
from tests.test_rag import make_pdf

HEADERS = {"X-API-Key": "test-key"}
FAST_SPEC = ModelSpec("fake/a", "A", True, 1.0, 1.0)
OTHER_SPEC = ModelSpec("fake/b", "B", True, 1.0, 1.0)


class _FakeTavily:
    async def search(self, *args, **kwargs):
        return {"results": []}


def _deep_agent(tools, orchestrator: list[AIMessage] | None = None):
    return build_deep_agent(
        orchestrator_model=_fake(
            "fake/orq",
            orchestrator
            or [
                tool_call_message(
                    "write_todos",
                    {"todos": [{"content": "Investigar", "status": "in_progress"}]},
                    "td1",
                ),
                _task("investigador_docs", "t1"),
                _task("redactor", "t2"),
                text_message("Informe listo."),
            ],
        ),
        researcher_model=_fake(
            "fake/inv",
            [
                tool_call_message("buscar_documentos", {"consulta": "cielo"}, "d1"),
                text_message("Hallazgo secreto del subagente."),
            ],
        ),
        writer_model=_fake("fake/red", [_writer_output()]),
        tools=tools,
        model_specs=SPECS,
        checkpointer=False,
    )


@contextmanager
def make_client(
    tmp_path: Path, *, fast=None, deep=None, graph=None, fast_model=None, **settings_kw
):
    """App real con Resources inyectados; `fast`/`deep` son listas de respuestas o agentes."""
    settings = Settings(
        docx_dir=tmp_path / "docx",
        chroma_dir=tmp_path / "chroma",
        data_dir=tmp_path,
        checkpoint_path=tmp_path / "checkpoints.sqlite",
        **settings_kw,
    )
    store = DocumentStore(DeterministicFakeEmbedding(size=16), str(tmp_path / "chroma"))
    tools = build_tools(store, _FakeTavily())
    if graph is None:
        fast_agent = None
        model = fast_model or (make_model(fast) if fast is not None else None)
        if model is not None:
            fast_agent = build_fast_agent(
                model=model,
                fallback_model=model,
                summary_model=model,
                tools=tools,
                checkpointer=False,
                model_specs={"fake/a": FAST_SPEC},
            )
        deep_agent = _deep_agent(tools, deep) if deep is not None else None
        graph = build_graph(
            fast_agent=fast_agent,
            deep_agent=deep_agent,
            settings=settings,
            checkpointer=InMemorySaver(),
            deep_semaphore=asyncio.Semaphore(2),
        )
    resources = Resources(
        embeddings=DeterministicFakeEmbedding(size=16),
        store=store,
        tavily=_FakeTavily(),
        whitelist={"fake/a": FAST_SPEC, "fake/b": OTHER_SPEC},
        graph=graph,
    )
    with TestClient(create_app(settings, resources)) as client:
        yield client


def parse_sse(body: str) -> list[tuple[str, dict]]:
    """Parsea el cuerpo SSE en `(evento, payload)`."""
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def chat(client: TestClient, **body):
    return client.post("/api/chat", json={"query": "hola", **body}, headers=HEADERS)


def test_requires_api_key(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        assert client.post("/api/chat", json={"query": "hola"}).status_code == 401
        assert client.get("/api/threads").status_code == 401


def test_non_stream_fast_returns_answer_usage_and_truncated(tmp_path):
    with make_client(tmp_path, fast=[text_message("Hola, soy el agente.")]) as client:
        resp = chat(client, stream=False)
    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == "Hola, soy el agente."
    uuid.UUID(body["thread_id"])
    assert body["truncated"] is False
    assert body["document_id"] is None
    assert body["usage"]["tokens"] > 0
    assert set(body["usage"]) == {"tokens", "searches", "tool_calls", "cost_usd"}


def test_stream_fast_emits_tokens_tool_and_done(tmp_path):
    fast = [
        tool_call_message("buscar_documentos", {"consulta": "x"}, "c1"),
        text_message("Hola mundo cruel."),
    ]
    with make_client(tmp_path, fast=fast) as client:
        resp = chat(client)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(resp.text)
    names = [name for name, _ in events]
    assert names[-1] == "done"
    assert set(names) == {"token", "tool", "done"}
    assert "".join(p["text"] for n, p in events if n == "token") == "Hola mundo cruel."
    assert [(p["name"], p["status"]) for n, p in events if n == "tool"] == [
        ("buscar_documentos", "start"),
        ("buscar_documentos", "end"),
    ]
    done = events[-1][1]
    # Sin document_id en fast. `answer` es la respuesta persistida (no el texto concatenado
    # de todas las llamadas al modelo).
    assert set(done) == {
        "thread_id",
        "usage",
        "truncated",
        "answer",
        "unsourced",
        "context",
        "citations",
    }
    assert done["answer"] and done["answer"] in "Hola mundo cruel."
    assert done["unsourced"] is False
    # No hubo búsqueda documental: el turno no tiene citas.
    assert done["citations"] == []
    # Ventana efectiva por defecto (200k): el historial se resume al 85 %.
    assert done["context"]["tokens"] > 0
    assert done["context"]["window"] == 200_000
    assert done["context"]["summary_at"] == 170_000
    assert done["truncated"] is False
    assert done["usage"]["tokens"] > 0


def test_stream_deep_emits_progress_tool_done_and_docx_download(tmp_path):
    with make_client(tmp_path, deep=[]) as client:  # [] -> orquestador por defecto
        resp = chat(client, mode="deep", query="informe del cielo")
        events = parse_sse(resp.text)
        names = [n for n, _ in events]
        assert names[-1] == "done" and "error" not in names

        progress = [p for n, p in events if n == "progress"]
        assert progress[0]["todos"] == [{"content": "Investigar", "status": "in_progress"}]
        actives = [p["active_subagent"] for p in progress]
        assert "investigador_docs" in actives and "redactor" in actives
        assert actives[-1] is None
        assert ("buscar_documentos", "start") in [
            (p["name"], p["status"]) for n, p in events if n == "tool"
        ]

        done = events[-1][1]
        assert done["document_id"]
        file = client.get(f"/api/documents/generated/{done['document_id']}", headers=HEADERS)
        assert file.status_code == 200
        assert file.content.startswith(b"PK")
        assert DOC["title"].replace(" ", "_") in file.headers["content-disposition"]


def test_subagent_tokens_do_not_leak_into_token_events(tmp_path):
    with make_client(tmp_path, deep=[]) as client:
        events = parse_sse(chat(client, mode="deep").text)
    text = "".join(p["text"] for n, p in events if n == "token")
    assert text == "Informe listo."
    assert "subagente" not in text and "Hallazgo" not in text


def test_deep_done_includes_the_citations_of_the_researcher(tmp_path):
    thread = str(uuid.uuid4())
    with make_client(tmp_path, deep=[]) as client:
        _upload_one(client, thread, "cielo.pdf", tmp_path, "El cielo es azul")
        events = parse_sse(
            chat(client, mode="deep", thread_id=thread, query="informe del cielo").text
        )
        done = events[-1][1]
        assert done["document_id"]
        history = client.get(f"/api/threads/{thread}", headers=HEADERS).json()
    # El pasaje lo recuperó el subagente, pero la cita queda en la respuesta del turno.
    assert [(c["source"], c["page"]) for c in done["citations"]] == [("cielo.pdf", 1)]
    assert done["citations"][0]["doc_version"]
    assert "cielo" in done["citations"][0]["excerpt"].lower()
    assert history[-1]["citations"] == done["citations"]


def test_translator_filters_by_namespace_and_metadata():
    from langchain_core.messages import AIMessageChunk

    chunk = AIMessageChunk(content="hola")
    meta = {"langgraph_node": "model", "lc_agent_name": "deep_agent"}

    def part(ns, meta=meta):
        return {"type": "messages", "ns": ns, "data": (chunk, meta)}

    tr = StreamTranslator("deep")
    assert tr.feed(part(("deep_agent:1",))) == [("token", {"text": "hola"})]
    assert tr.feed(part(("deep_agent:1", "tools:2"))) == []  # subagente
    assert tr.feed(part(())) == []  # nodo del grafo padre
    assert tr.feed(part(("deep_agent:1",), {**meta, "langgraph_node": "tools"})) == []
    assert tr.feed(part(("deep_agent:1",), {**meta, "lc_agent_name": "redactor"})) == []
    assert StreamTranslator("fast").feed(part(("deep_agent:1",))) == []


def test_model_outside_whitelist_is_422(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        assert chat(client, model="otro/modelo", stream=False).status_code == 422


def test_invalid_request_bodies_are_422(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        assert chat(client, query="   ").status_code == 422
        assert chat(client, query="a" * 4001).status_code == 422
        assert chat(client, thread_id="no-es-uuid").status_code == 422
        assert chat(client, mode="auto").status_code == 422
        # Una selección vacía no es "todos": se omite el campo para eso.
        assert chat(client, sources=[]).status_code == 422


def test_chat_request_normalizes_sources():
    from pydantic import ValidationError

    from schemas import MAX_SOURCES, ChatRequest

    assert ChatRequest(query="x").sources is None
    assert ChatRequest(query="x", sources=None).sources is None
    assert ChatRequest(query="x", sources=[" b.pdf ", "a.pdf", "b.pdf"]).sources == [
        "b.pdf",
        "a.pdf",
    ]
    for invalid in ([], [""], ["   "], ["a.pdf"] + [f"{i}.pdf" for i in range(MAX_SOURCES)]):
        with pytest.raises(ValidationError):
            ChatRequest(query="x", sources=invalid)


def _upload_scope_docs(client: TestClient, thread: str, tmp_path: Path) -> None:
    """Sube `propuesta_a.pdf` (30 dias de soporte) y `propuesta_b.pdf` (45 dias) al hilo."""
    a = make_pdf(tmp_path / "a.pdf", ["La propuesta A ofrece 30 dias de soporte"])
    b = make_pdf(tmp_path / "b.pdf", ["La propuesta B ofrece 45 dias de soporte"])
    resp = client.post(
        f"/api/threads/{thread}/documents",
        files=[
            ("files", ("propuesta_a.pdf", a.read_bytes())),
            ("files", ("propuesta_b.pdf", b.read_bytes())),
        ],
        headers=HEADERS,
    )
    assert resp.status_code == 200, resp.text


def test_chat_sources_restrict_the_turn_scope(tmp_path):
    thread = str(uuid.uuid4())
    model = make_model(
        [
            tool_call_message("buscar_documentos", {"consulta": "días de soporte"}, "c1"),
            text_message("Son 30 días."),
        ]
    )
    with make_client(tmp_path, fast_model=model) as client:
        _upload_scope_docs(client, thread, tmp_path)
        resp = chat(client, stream=False, thread_id=thread, sources=["propuesta_a.pdf"])
        assert resp.status_code == 200, resp.text
        assert resp.json()["answer"] == "Son 30 días."

    # El prompt del turno lista solo el archivo elegido.
    system = model.received[0][0].content
    assert '<archivo nombre="propuesta_a.pdf"/>' in system
    assert "propuesta_b.pdf" not in system
    assert "acotada a esos archivos" in system
    # La búsqueda documental del turno devolvió solo fragmentos de ese archivo.
    tool_msgs = [m for m in model.received[1] if isinstance(m, ToolMessage)]
    assert tool_msgs and 'fuente="propuesta_a.pdf"' in tool_msgs[0].content
    assert "propuesta_b.pdf" not in tool_msgs[0].content


def test_chat_source_missing_from_thread_is_400(tmp_path):
    thread = str(uuid.uuid4())
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        _upload_scope_docs(client, thread, tmp_path)
        missing = chat(
            client,
            stream=False,
            thread_id=thread,
            sources=["propuesta_a.pdf", "propuesta_c.pdf"],
        )
        assert missing.status_code == 400
        assert missing.json()["detail"] == (
            "Documentos no disponibles en este hilo: propuesta_c.pdf"
        )

        deleted = client.delete(
            f"/api/threads/{thread}/documents/propuesta_a.pdf", headers=HEADERS
        )
        assert deleted.status_code == 200
        removed = chat(client, stream=False, thread_id=thread, sources=["propuesta_a.pdf"])
        assert removed.status_code == 400
        assert "propuesta_a.pdf" in removed.json()["detail"]

        # Ningún pedido rechazado registró la conversación.
        assert client.get("/api/threads", headers=HEADERS).json()["items"] == []


def test_selected_model_is_used_in_fast_mode(tmp_path):
    primary = make_model([text_message("del primario")])
    other = make_model([text_message("del elegido")])
    store = DocumentStore(DeterministicFakeEmbedding(size=16), str(tmp_path / "chroma"))
    agent = build_fast_agent(
        model=primary,
        fallback_model=primary,
        summary_model=primary,
        tools=build_tools(store, _FakeTavily()),
        checkpointer=False,
        model_specs={"fake/a": FAST_SPEC, "fake/b": OTHER_SPEC},
        models={"fake/a": primary, "fake/b": other},
        primary_model_id="fake/a",
    )
    settings = Settings(docx_dir=tmp_path / "docx")
    graph = build_graph(
        fast_agent=agent,
        deep_agent=None,
        settings=settings,
        checkpointer=InMemorySaver(),
        deep_semaphore=asyncio.Semaphore(1),
    )
    with make_client(tmp_path, graph=graph) as client:
        body = chat(client, stream=False, model="fake/b").json()
    assert body["answer"] == "del elegido"
    assert primary.received == []


def test_graph_error_in_stream_gives_generic_error_event(tmp_path):
    class Boom:
        async def astream(self, *args, **kwargs):
            raise RuntimeError("detalle interno secreto")
            yield  # pragma: no cover

    with make_client(tmp_path, graph=Boom()) as client:
        resp = chat(client)
    events = parse_sse(resp.text)
    assert [n for n, _ in events] == ["error"]
    message = events[0][1]["message"]
    assert "secreto" not in message and "Traceback" not in message
    assert "secreto" not in resp.text


def test_graph_error_without_stream_is_generic_500(tmp_path):
    class Boom:
        async def ainvoke(self, *args, **kwargs):
            raise RuntimeError("detalle interno secreto")

    with make_client(tmp_path, graph=Boom()) as client:
        resp = chat(client, stream=False)
    assert resp.status_code == 500
    assert "secreto" not in resp.text


def test_fast_failing_model_error_event_has_no_stack(tmp_path):
    model = FailingChatModel(messages=iter([]), received=[])
    store = DocumentStore(DeterministicFakeEmbedding(size=16), str(tmp_path / "chroma"))
    agent = build_fast_agent(
        model=model,
        fallback_model=model,
        summary_model=model,
        tools=build_tools(store, _FakeTavily()),
        checkpointer=False,
    )
    settings = Settings(docx_dir=tmp_path / "docx")
    graph = build_graph(
        fast_agent=agent,
        deep_agent=None,
        settings=settings,
        checkpointer=InMemorySaver(),
        deep_semaphore=asyncio.Semaphore(1),
    )
    with make_client(tmp_path, graph=graph) as client:
        events = parse_sse(chat(client).text)
    assert events[-1][0] == "error"
    assert "Traceback" not in json.dumps(events)


def test_multi_turn_same_thread_keeps_history(tmp_path):
    thread = str(uuid.uuid4())
    with make_client(tmp_path, fast=[text_message("Primera."), text_message("Segunda.")]) as client:
        first = chat(client, stream=False, thread_id=thread, query="uno").json()
        second = chat(client, stream=False, thread_id=thread, query="dos").json()
        assert first["thread_id"] == second["thread_id"] == thread
        history = client.get(f"/api/threads/{thread}", headers=HEADERS)
    assert history.status_code == 200
    assert history.json() == [
        {"role": "human", "content": "uno", "citations": []},
        {"role": "ai", "content": "Primera.", "citations": []},
        {"role": "human", "content": "dos", "citations": []},
        {"role": "ai", "content": "Segunda.", "citations": []},
    ]


def test_thread_history_excludes_tool_messages(tmp_path):
    fast = [tool_call_message("buscar_documentos", {"consulta": "x"}, "c1"), text_message("Listo.")]
    with make_client(tmp_path, fast=fast) as client:
        thread = chat(client, stream=False).json()["thread_id"]
        history = client.get(f"/api/threads/{thread}", headers=HEADERS).json()
    assert [m["role"] for m in history] == ["human", "ai"]
    assert history[-1]["content"] == "Listo."


def _upload_one(client: TestClient, thread: str, name: str, tmp_path: Path, text: str) -> None:
    """Sube un PDF de una página con `text` y el nombre `name` a la conversación."""
    pdf = make_pdf(tmp_path / f"upload-{name}", [text])
    resp = client.post(
        f"/api/threads/{thread}/documents",
        files=[("files", (name, pdf.read_bytes()))],
        headers=HEADERS,
    )
    assert resp.status_code == 200, resp.text


def _docs_turn():
    """Modelo que busca en los documentos y responde citando archivo y página."""
    return make_model(
        [
            tool_call_message("buscar_documentos", {"consulta": "días de soporte"}, "c1"),
            text_message("Ofrece 30 días de soporte (propuesta_a.pdf, p. 1)."),
        ]
    )


def test_stream_done_includes_the_citations_of_the_turn(tmp_path):
    thread = str(uuid.uuid4())
    with make_client(tmp_path, fast_model=_docs_turn()) as client:
        _upload_one(
            client, thread, "propuesta_a.pdf", tmp_path, "La propuesta A ofrece 30 dias de soporte"
        )
        done = parse_sse(chat(client, thread_id=thread).text)[-1][1]
        history = client.get(f"/api/threads/{thread}", headers=HEADERS).json()

    (citation,) = done["citations"]
    assert citation["id"] == "c1"
    assert citation["source"] == "propuesta_a.pdf"
    assert citation["page"] == 1
    assert citation["doc_version"]
    assert "30 dias de soporte" in citation["excerpt"]
    # La misma cita queda adjunta a la respuesta guardada: sobrevive al reload del hilo.
    assert history[-1]["citations"] == done["citations"]


def test_non_stream_response_includes_the_citations_of_the_turn(tmp_path):
    thread = str(uuid.uuid4())
    with make_client(tmp_path, fast_model=_docs_turn()) as client:
        _upload_one(
            client, thread, "propuesta_a.pdf", tmp_path, "La propuesta A ofrece 30 dias de soporte"
        )
        body = chat(client, stream=False, thread_id=thread).json()
    assert body["answer"] == "Ofrece 30 días de soporte (propuesta_a.pdf, p. 1)."
    assert [(c["source"], c["page"]) for c in body["citations"]] == [("propuesta_a.pdf", 1)]
    assert body["citations"][0]["excerpt"]


def test_history_keeps_the_original_version_after_replacing_the_file(tmp_path):
    thread = str(uuid.uuid4())
    with make_client(tmp_path, fast_model=_docs_turn()) as client:
        _upload_one(
            client, thread, "propuesta_a.pdf", tmp_path, "La propuesta A ofrece 30 dias de soporte"
        )
        done = parse_sse(chat(client, thread_id=thread).text)[-1][1]
        original = done["citations"][0]
        # Re-subir el mismo nombre crea una versión nueva y borra los chunks anteriores.
        _upload_one(
            client,
            thread,
            "propuesta_a.pdf",
            tmp_path,
            "La propuesta A ahora ofrece 60 dias de soporte",
        )
        versions = client.get(
            f"/api/threads/{thread}/documents", headers=HEADERS
        ).json()["versions"]

        history = client.get(f"/api/threads/{thread}", headers=HEADERS).json()

    assert versions["propuesta_a.pdf"] != original["doc_version"]
    # La cita del turno anterior conserva su versión y su texto, no la versión nueva.
    (kept,) = history[-1]["citations"]
    assert kept["doc_version"] == original["doc_version"]
    assert kept["excerpt"] == original["excerpt"]


def test_threads_list_and_pagination(tmp_path):
    with make_client(tmp_path, fast=[text_message(f"r{i}") for i in range(3)]) as client:
        ids = [
            chat(client, stream=False, query=f"consulta {i}").json()["thread_id"] for i in range(3)
        ]
        full = client.get("/api/threads", headers=HEADERS).json()
        assert [t["thread_id"] for t in full["items"]] == ids[::-1]  # más reciente primero
        assert full["items"][0]["title"] == "consulta 2"
        assert full["next_offset"] is None

        page1 = client.get("/api/threads?limit=2", headers=HEADERS).json()
        assert len(page1["items"]) == 2 and page1["next_offset"] == 2
        page2 = client.get("/api/threads?limit=2&offset=2", headers=HEADERS).json()
        assert [t["thread_id"] for t in page2["items"]] == [ids[0]]
        assert page2["next_offset"] is None

        assert client.get("/api/threads?limit=0", headers=HEADERS).status_code == 422
        assert client.get("/api/threads?limit=101", headers=HEADERS).status_code == 422


def test_thread_404_and_invalid_id(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        assert client.get(f"/api/threads/{uuid.uuid4()}", headers=HEADERS).status_code == 404
        assert client.get("/api/threads/no-uuid", headers=HEADERS).status_code == 422


def test_json_body_over_limit_is_413(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        resp = client.post(
            "/api/chat",
            content=b'{"query": "' + b"a" * 70_000 + b'"}',
            headers={**HEADERS, "Content-Type": "application/json"},
        )
    assert resp.status_code == 413


async def test_disconnect_cancels_graph_run(tmp_path):
    """Si el consumidor del stream se cancela, el grafo se cierra (sin tasks colgadas)."""
    from api.routes_chat import _event_stream
    from harness.context import AgentContext
    from schemas import ChatRequest

    state = {"started": asyncio.Event(), "closed": False}

    class Slow:
        async def astream(self, *args, **kwargs):
            try:
                state["started"].set()
                await asyncio.sleep(30)
                yield {"type": "custom", "ns": (), "data": {}}
            finally:
                state["closed"] = True

    stream = _event_stream(
        Slow(),
        None,
        {},
        {"configurable": {"thread_id": "t"}},
        AgentContext(),
        ChatRequest(query="x"),
        "reservation",
    )
    task = asyncio.create_task(anext(stream))
    await state["started"].wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert state["closed"] is True


def test_chunked_json_over_limit_is_413_without_content_length(tmp_path):
    def body():
        yield b'{"query": "'
        for _ in range(8):
            yield b"a" * 10_000
        yield b'"}'

    with make_client(tmp_path, fast=[text_message("x")]) as client:
        resp = client.post(
            "/api/chat", content=body(), headers={**HEADERS, "Content-Type": "application/json"}
        )
    assert resp.status_code == 413


def test_chunked_multipart_over_limit_is_413(tmp_path):
    boundary = "xBOUNDARYx"

    def body():
        yield (
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="a.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n%PDF-"
        ).encode()
        for _ in range(3):  # 3 MB > 10 * 0 MB + 1 MB de margen
            yield b"0" * (1024 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    with make_client(tmp_path, fast=[text_message("x")]) as client:
        client.app.state.settings.max_upload_mb = 1
        # Tope bajo para el test: con 1 MB por archivo el límite total es 11 MB.
        import api.security as security

        original = security.MAX_UPLOAD_FILES
        security.MAX_UPLOAD_FILES = 1
        try:
            resp = client.post(
                f"/api/threads/{uuid.uuid4()}/documents",
                content=body(),
                headers={**HEADERS, "Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
        finally:
            security.MAX_UPLOAD_FILES = original
    assert resp.status_code == 413


def test_thread_is_indexed_only_after_successful_run(tmp_path):
    class Boom:
        async def astream(self, *args, **kwargs):
            raise RuntimeError("x")
            yield  # pragma: no cover

    with make_client(tmp_path, graph=Boom()) as client:
        chat(client)
        assert client.get("/api/threads", headers=HEADERS).json()["items"] == []


def test_docs_are_disabled_by_default(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")]) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404


async def test_deep_state_with_sqlite_saver_has_no_msgpack_warning(tmp_path, caplog):
    import warnings

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    from harness.context import AgentContext

    settings = Settings(docx_dir=tmp_path / "docx")
    store = DocumentStore(DeterministicFakeEmbedding(size=16), str(tmp_path / "chroma"))
    from langgraph.checkpoint.serde import jsonplus

    from persistence.checkpoints import checkpoint_serde

    jsonplus._warned_unregistered_types.clear()  # el warning sale una vez por tipo y proceso
    async with aiosqlite.connect(tmp_path / "cp.sqlite") as conn:
        saver = AsyncSqliteSaver(conn, serde=checkpoint_serde())
        graph = build_graph(
            fast_agent=None,
            deep_agent=_deep_agent(build_tools(store, _FakeTavily())),
            settings=settings,
            checkpointer=saver,
            deep_semaphore=asyncio.Semaphore(1),
        )
        config = {"configurable": {"thread_id": "t"}}
        from langchain_core.messages import HumanMessage

        with warnings.catch_warnings(record=True) as caught, caplog.at_level("WARNING"):
            warnings.simplefilter("always")
            await graph.ainvoke(
                {"messages": [HumanMessage("informe")], "mode": "deep"},
                config,
                context=AgentContext(),
                version="v2",
            )
            values = (await graph.aget_state(config)).values
    assert values["document_model"].title == DOC["title"]
    assert "unregistered type" not in caplog.text
    assert not [w for w in caught if "unregistered" in str(w.message)]


def test_daily_spend_cap_rejects_new_runs(tmp_path):
    with make_client(tmp_path, fast=[text_message("x")], daily_max_usd=0.05) as client:
        resp = chat(client)
    assert resp.status_code == 429
    assert "tope de gasto diario" in resp.json()["detail"]


def test_thread_context_endpoint(tmp_path):
    with make_client(tmp_path, fast=[text_message("hola")]) as client:
        done = parse_sse(chat(client).text)[-1][1]
        thread = done["thread_id"]
        resp = client.get(f"/api/threads/{thread}/context", headers=HEADERS)
        assert resp.status_code == 200
        assert resp.json() == done["context"]
        missing = client.get(f"/api/threads/{uuid.uuid4()}/context", headers=HEADERS)
        assert missing.status_code == 404
        invalid = client.get("/api/threads/no-uuid/context", headers=HEADERS)
        assert invalid.status_code == 422
