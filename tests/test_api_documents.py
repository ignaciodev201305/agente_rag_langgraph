"""Tests de los documentos por conversación y los DOCX, con la app real y sin red."""

import uuid
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding

from api.main import create_app
from bootstrap import Resources
from persistence.docx_export import export_docx
from persistence.rag.store import DocumentStore
from schemas import DocumentModel
from settings import Settings
from tests.test_api_chat import HEADERS, _FakeTavily
from tests.test_rag import make_docx, make_pdf

THREAD = str(uuid.uuid4())
DOCS = f"/api/threads/{THREAD}/documents"


@contextmanager
def make_client(tmp_path: Path, **settings_kw):
    """App real con un store en `tmp_path`; el grafo no se usa."""
    settings = Settings(
        docx_dir=tmp_path / "docx",
        chroma_dir=tmp_path / "chroma",
        data_dir=tmp_path,
        checkpoint_path=tmp_path / "checkpoints.sqlite",
        **settings_kw,
    )
    embeddings = DeterministicFakeEmbedding(size=16)
    resources = Resources(
        embeddings=embeddings,
        store=DocumentStore(embeddings, str(tmp_path / "chroma")),
        tavily=_FakeTavily(),
        whitelist={},
        graph=object(),
    )
    with TestClient(create_app(settings, resources)) as client:
        yield client


def _pdf(tmp_path: Path, name: str = "a.pdf", text: str = "El cielo es azul") -> bytes:
    return make_pdf(tmp_path / f"src_{name}", [text]).read_bytes()


def _pdf_pages(tmp_path: Path, pages: list[str], name: str = "a.pdf") -> bytes:
    return make_pdf(tmp_path / f"src_{name}", pages).read_bytes()


def _docx(tmp_path: Path, name: str = "b.docx") -> bytes:
    return make_docx(tmp_path / f"src_{name}", "Texto del documento").read_bytes()


def _upload(client, files: list[tuple[str, bytes]]):
    return client.post(
        DOCS, files=[("files", (name, data)) for name, data in files], headers=HEADERS
    )


def test_requires_api_key(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get(DOCS).status_code == 401
        assert client.post(DOCS, files=[("files", ("a.pdf", b"%PDF-"))]).status_code == 401


def test_upload_two_valid_files_returns_both(tmp_path):
    with make_client(tmp_path) as client:
        resp = _upload(client, [("a.pdf", _pdf(tmp_path)), ("b.docx", _docx(tmp_path))])
        assert resp.status_code == 200
        body = resp.json()
        assert [f["name"] for f in body["files"]] == ["a.pdf", "b.docx"]
        assert all(f["chunks"] >= 1 for f in body["files"])
        assert body["rejected"] == []
        listed = client.get(DOCS, headers=HEADERS).json()
        assert listed["sources"] == ["a.pdf", "b.docx"]


def test_upload_reports_pages_without_text(tmp_path):
    """Un PDF con una hoja vacía se indexa igual y avisa qué página quedó sin texto."""
    import asyncio

    pages = ["Texto p1", "", "Texto p3"]
    with make_client(tmp_path) as client:
        resp = _upload(client, [("contrato.pdf", _pdf_pages(tmp_path, pages, "contrato.pdf"))])
        body = resp.json()
        assert resp.status_code == 200
        assert body["rejected"] == []
        uploaded = body["files"][0]
        assert (uploaded["pages_total"], uploaded["empty_pages"], uploaded["chunks"]) == (3, [2], 2)
        assert "2 de 3" in uploaded["warning"]
        assert "página 2" in uploaded["warning"]
        # El aviso no bloquea: el archivo quedó indexado, listado y consultable.
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == ["contrato.pdf"]
        found = asyncio.run(client.app.state.store.search("Texto p3", k=6, thread_id=THREAD))
        # Solo las páginas con texto quedaron en el índice: la 2 no aportó fragmentos.
        assert {r.metadata["page"] for r in found} == {1, 3}


def test_upload_without_empty_pages_has_no_warning(tmp_path):
    with make_client(tmp_path) as client:
        body = _upload(
            client,
            [
                ("a.pdf", _pdf_pages(tmp_path, ["Texto p1", "Texto p2", "Texto p3"])),
                ("b.docx", _docx(tmp_path)),
            ],
        ).json()
    pdf, docx = body["files"]
    assert (pdf["pages_total"], pdf["empty_pages"], pdf["warning"]) == (3, [], None)
    # Los DOCX no tienen páginas: no devuelven cobertura.
    assert (docx["pages_total"], docx["empty_pages"], docx["warning"]) == (None, [], None)


def test_coverage_warning_signals_only_partial_extraction():
    from api.routes_documents import coverage_warning

    assert coverage_warning(3, []) is None
    assert coverage_warning(None, []) is None
    assert coverage_warning(3, [2]) == (
        "Se extrajo texto de 2 de 3 páginas. Sin texto extraíble en la página 2."
    )
    assert coverage_warning(10, [4, 7]) == (
        "Se extrajo texto de 8 de 10 páginas. Sin texto extraíble en las páginas 4 y 7."
    )
    # Con muchas páginas vacías se listan las primeras y se resume el resto.
    assert coverage_warning(20, list(range(1, 13))) == (
        "Se extrajo texto de 8 de 20 páginas. "
        "Sin texto extraíble en las páginas 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 y 2 más."
    )


def test_listed_documents_carry_their_active_version(tmp_path):
    with make_client(tmp_path) as client:
        _upload(client, [("a.pdf", _pdf(tmp_path))])
        listed = client.get(DOCS, headers=HEADERS).json()
        # El cliente compara esta versión con la `doc_version` de cada cita para avisar si
        # el archivo se reemplazó (o se quitó del hilo).
        assert set(listed["versions"]) == {"a.pdf"}
        first = listed["versions"]["a.pdf"]
        assert first
        _upload(client, [("a.pdf", _pdf(tmp_path, text="Otra version del archivo"))])
        assert client.get(DOCS, headers=HEADERS).json()["versions"]["a.pdf"] != first


def test_rejects_bad_extension_and_fake_signature(tmp_path):
    with make_client(tmp_path) as client:
        body = _upload(
            client,
            [
                ("notas.txt", b"hola"),
                ("falso.pdf", b"no soy un pdf"),
                ("falso.docx", b"%PDF-1.4 soy un pdf con extension docx"),
                ("ok.pdf", _pdf(tmp_path)),
            ],
        ).json()
    assert [f["name"] for f in body["files"]] == ["ok.pdf"]
    assert {r["name"] for r in body["rejected"]} == {"notas.txt", "falso.pdf", "falso.docx"}
    assert all(r["reason"] for r in body["rejected"])


def test_rejects_file_over_limit_without_indexing(tmp_path):
    with make_client(tmp_path, max_upload_mb=1) as client:
        big = b"%PDF-" + b"0" * (1024 * 1024 + 1)
        body = _upload(client, [("grande.pdf", big), ("ok.pdf", _pdf(tmp_path))]).json()
        assert [f["name"] for f in body["files"]] == ["ok.pdf"]
        assert body["rejected"][0]["name"] == "grande.pdf"
        assert "1 MB" in body["rejected"][0]["reason"]
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == ["ok.pdf"]


def test_rejects_docx_with_excessive_expansion(tmp_path, monkeypatch):
    import persistence.rag.loader as loader

    monkeypatch.setattr(loader, "MAX_DOCX_UNCOMPRESSED_BYTES", 100)
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "a" * 1_000)
    with make_client(tmp_path) as client:
        body = _upload(client, [("grande.docx", data.getvalue())]).json()
        assert body["files"] == []
        assert body["rejected"][0]["name"] == "grande.docx"
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == []


def test_path_traversal_name_is_sanitized(tmp_path):
    with make_client(tmp_path) as client:
        body = _upload(client, [("../../etc/evil.pdf", _pdf(tmp_path))]).json()
        assert body["files"][0]["name"] == "evil.pdf"
        body = _upload(client, [(r"..\..\otro.pdf", _pdf(tmp_path))]).json()
        assert body["files"][0]["name"] == "otro.pdf"
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == [
            "evil.pdf",
            "otro.pdf",
        ]


def test_empty_file_and_invalid_pdf_content_are_rejected(tmp_path):
    with make_client(tmp_path) as client:
        body = _upload(
            client, [("vacio.pdf", b""), ("roto.pdf", b"%PDF-1.4 basura sin estructura")]
        ).json()
    assert body["files"] == []
    assert {r["name"] for r in body["rejected"]} == {"vacio.pdf", "roto.pdf"}


def test_too_many_files_is_400(tmp_path):
    with make_client(tmp_path) as client:
        resp = _upload(client, [(f"f{i}.pdf", b"%PDF-") for i in range(11)])
    assert resp.status_code == 400


def test_temp_files_are_removed(tmp_path, monkeypatch):
    created: list[str] = []
    import tempfile

    real = tempfile.mkstemp

    def spy(*args, **kwargs):
        fd, name = real(*args, **kwargs)
        created.append(name)
        return fd, name

    monkeypatch.setattr("api.routes_documents.tempfile.mkstemp", spy)
    with make_client(tmp_path) as client:
        _upload(client, [("a.pdf", _pdf(tmp_path)), ("x.pdf", b"mal"), ("b.docx", _docx(tmp_path))])
    assert len(created) == 3  # uno por archivo, incluido el rechazado por firma
    assert not any(Path(name).exists() for name in created)


def test_delete_and_404(tmp_path):
    with make_client(tmp_path) as client:
        _upload(client, [("a.pdf", _pdf(tmp_path))])
        resp = client.delete(f"{DOCS}/a.pdf", headers=HEADERS)
        assert resp.status_code == 200 and resp.json()["chunks_deleted"] >= 1
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == []
        assert client.delete(f"{DOCS}/a.pdf", headers=HEADERS).status_code == 404
        # ".." lo normaliza el cliente HTTP: nunca llega a borrar nada.
        assert client.delete(f"{DOCS}/..", headers=HEADERS).status_code in (400, 404, 405)


def test_download_generated_docx(tmp_path):
    import asyncio

    doc = DocumentModel(
        title="Informe de prueba",
        objective="Probar.",
        sections=[{"title": "S", "paragraphs": [{"text": "p"}]}],
    )
    with make_client(tmp_path) as client:
        document_id = asyncio.run(export_docx(doc, tmp_path / "docx"))
        resp = client.get(f"/api/documents/generated/{document_id}", headers=HEADERS)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert "Informe_de_prueba.docx" in resp.headers["content-disposition"]
        assert resp.content.startswith(b"PK")


def test_download_invalid_and_missing_ids(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/documents/generated/no-uuid", headers=HEADERS).status_code == 400
        missing = client.get(f"/api/documents/generated/{uuid.uuid4()}", headers=HEADERS)
        assert missing.status_code == 404


def test_documents_are_scoped_to_their_thread(tmp_path):
    other = f"/api/threads/{uuid.uuid4()}/documents"
    with make_client(tmp_path) as client:
        _upload(client, [("a.pdf", _pdf(tmp_path))])
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == ["a.pdf"]
        assert client.get(other, headers=HEADERS).json()["sources"] == []
        # Borrar desde otra conversación no toca el archivo de esta.
        assert client.delete(f"{other}/a.pdf", headers=HEADERS).status_code == 404
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == ["a.pdf"]


def test_invalid_thread_id_is_422(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/threads/no-uuid/documents", headers=HEADERS).status_code == 422


def test_embeddings_rate_limit_has_its_own_reason(tmp_path):
    import httpx
    import openai

    from api.routes_documents import RATE_LIMIT_ERROR

    async def rate_limited(*args, **kwargs):
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
        raise openai.RateLimitError(
            "rate limit", response=httpx.Response(429, request=request), body=None
        )

    with make_client(tmp_path) as client:
        client.app.state.store.add_file_with_report = rate_limited
        body = _upload(client, [("a.pdf", _pdf(tmp_path))]).json()
    assert body["files"] == []
    assert body["rejected"] == [{"name": "a.pdf", "reason": RATE_LIMIT_ERROR}]


def test_cross_site_post_is_rejected_before_indexing(tmp_path):
    # Simula una página ajena que manda un POST simple al proxy de Vite (que agrega la key).
    cross_site = {**HEADERS, "Origin": "https://malicioso.example", "Sec-Fetch-Site": "cross-site"}
    with make_client(tmp_path) as client:
        resp = client.post(DOCS, files=[("files", ("a.pdf", _pdf(tmp_path)))], headers=cross_site)
        assert resp.status_code == 403
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == []
        # Lo mismo sin Sec-Fetch-Site (navegadores viejos): manda el Origin.
        no_site = {**HEADERS, "Origin": "https://malicioso.example"}
        assert client.delete(f"{DOCS}/a.pdf", headers=no_site).status_code == 403


def test_same_origin_and_allowed_origins_pass(tmp_path):
    with make_client(tmp_path) as client:
        # El cliente propio abierto en 127.0.0.1 (no listado en ALLOWED_ORIGINS) es same-origin.
        same = {**HEADERS, "Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "same-origin"}
        assert _upload_with(client, same).status_code == 200
        allowed = {**HEADERS, "Origin": "http://127.0.0.1:5173"}
        assert _upload_with(client, allowed).status_code == 200
        # Las lecturas no se bloquean: las frena CORS al no exponer la respuesta.
        reads = {**HEADERS, "Origin": "https://malicioso.example", "Sec-Fetch-Site": "cross-site"}
        assert client.get(DOCS, headers=reads).status_code == 200


def _upload_with(client, headers):
    return client.post(DOCS, files=[("files", ("a.pdf", b"%PDF-"))], headers=headers)



def test_failed_replace_keeps_previous_version_and_preserves_rate_limit(tmp_path):
    """Un RateLimitError real en embeddings se reporta como tal y conserva la versión previa."""
    import asyncio
    from unittest.mock import patch

    import httpx
    import openai

    from api.routes_documents import RATE_LIMIT_ERROR

    with make_client(tmp_path) as client:
        _upload(client, [("a.pdf", _pdf(tmp_path, text="El plazo de entrega es de 45 dias"))])
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
        rate_err = openai.RateLimitError(
            "rate limit", response=httpx.Response(429, request=request), body=None
        )
        with patch.object(
            type(client.app.state.store._embeddings), "embed_documents", side_effect=rate_err
        ):
            body = _upload(
                client, [("a.pdf", _pdf(tmp_path, text="El plazo de entrega es de 60 dias"))]
            ).json()
        assert body["files"] == []
        assert body["rejected"] == [{"name": "a.pdf", "reason": RATE_LIMIT_ERROR}]
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == ["a.pdf"]
        found = asyncio.run(client.app.state.store.search("plazo", k=6, thread_id=THREAD))
        assert found and all("45 dias" in r.page_content for r in found)


def test_indexing_error_reports_previous_version_kept(tmp_path):
    from persistence.rag.store import IndexingError

    with make_client(tmp_path) as client:
        _upload(client, [("a.pdf", _pdf(tmp_path, text="Plazo de 45 dias"))])
        real_add = client.app.state.store._add_file
        client.app.state.store._add_file = lambda *a, **kw: (_ for _ in ()).throw(
            IndexingError("boom")
        )
        try:
            body = _upload(client, [("a.pdf", _pdf(tmp_path, text="Plazo de 60 dias"))]).json()
        finally:
            client.app.state.store._add_file = real_add
        assert body["files"] == []
        assert "versión anterior" in body["rejected"][0]["reason"]
        assert client.get(DOCS, headers=HEADERS).json()["sources"] == ["a.pdf"]
