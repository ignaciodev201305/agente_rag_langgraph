"""Tests del pipeline RAG con embeddings falsos y Chroma temporal (sin red)."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document as DocxDocument
from langchain_core.embeddings import DeterministicFakeEmbedding

from persistence.rag.loader import PdfCoverage, load_file, load_file_with_coverage
from persistence.rag.store import DocumentStore


def make_pdf(path: Path, pages: list[str]) -> Path:
    """Escribe un PDF mínimo con una línea de texto por página."""
    objs: list[bytes] = []
    n = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    font_id = 3 + 2 * n
    for i, text in enumerate(pages):
        content_id = 4 + 2 * i
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    path.write_bytes(bytes(out))
    return path


def make_docx(path: Path, text: str) -> Path:
    """Escribe un DOCX con un párrafo."""
    doc = DocxDocument()
    doc.add_paragraph(text)
    doc.save(str(path))
    return path


@pytest.fixture
def store(tmp_path: Path) -> DocumentStore:
    return DocumentStore(DeterministicFakeEmbedding(size=32), str(tmp_path / "chroma"))


async def test_add_list_search_delete_pdf(store: DocumentStore, tmp_path: Path):
    pdf = make_pdf(tmp_path / "tmp123.pdf", ["Hola mundo primera pagina", "Segunda pagina gatos"])
    added = await store.add_file(str(pdf), "informe.pdf")
    assert added >= 2
    assert await store.list_sources() == ["informe.pdf"]

    results = await store.search("gatos", k=3)
    assert results
    assert all(r.metadata["source"] == "informe.pdf" for r in results)
    assert {r.metadata["page"] for r in results} <= {1, 2}
    assert all("chunk_id" in r.metadata for r in results)

    # Re-subir no duplica
    assert await store.add_file(str(pdf), "informe.pdf") == added
    assert len(await store.search("gatos", k=20)) == added

    assert await store.delete_source("informe.pdf") == added
    assert await store.list_sources() == []
    assert await store.delete_source("informe.pdf") == 0


async def test_two_files_keep_both_sources(store: DocumentStore, tmp_path: Path):
    pdf = make_pdf(tmp_path / "a.pdf", ["Texto del pdf"])
    docx = make_docx(tmp_path / "b.docx", "Texto del docx")
    await store.add_file(str(pdf), "uno.pdf")
    await store.add_file(str(docx), "dos.docx")
    assert await store.list_sources() == ["dos.docx", "uno.pdf"]
    docx_chunks = await store.search("docx", k=6)
    docx_meta = [r.metadata for r in docx_chunks if r.metadata["source"] == "dos.docx"]
    assert docx_meta
    assert "page" not in docx_meta[0]


async def test_source_is_basename(store: DocumentStore, tmp_path: Path):
    docx = make_docx(tmp_path / "x.docx", "Contenido")
    await store.add_file(str(docx), "../../etc/secreto.docx")
    assert await store.list_sources() == ["secreto.docx"]
    with pytest.raises(ValueError):
        await store.delete_source("   ")


def test_invalid_extension(tmp_path: Path):
    txt = tmp_path / "a.txt"
    txt.write_text("hola")
    with pytest.raises(ValueError, match=r"\.pdf y \.docx"):
        load_file(str(txt), "a.txt")


async def test_add_file_invalid_extension(store: DocumentStore, tmp_path: Path):
    txt = tmp_path / "a.txt"
    txt.write_text("hola")
    with pytest.raises(ValueError):
        await store.add_file(str(txt), "a.txt")


def test_docx_rejects_zip_expansion_and_entry_count(tmp_path, monkeypatch):
    import persistence.rag.loader as loader

    path = tmp_path / "bomb.docx"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "a" * 10_000)
        archive.writestr("other", "b")
    monkeypatch.setattr(loader, "MAX_DOCX_UNCOMPRESSED_BYTES", 9_999)
    with pytest.raises(ValueError, match="descomprimido"):
        load_file(str(path), path.name)
    monkeypatch.setattr(loader, "MAX_DOCX_UNCOMPRESSED_BYTES", 20_000)
    monkeypatch.setattr(loader, "MAX_DOCX_ENTRIES", 1)
    with pytest.raises(ValueError, match="entradas"):
        load_file(str(path), path.name)


@pytest.mark.parametrize("extension", ["pdf", "docx"])
def test_rejects_excessive_extracted_text(tmp_path, monkeypatch, extension):
    import persistence.rag.loader as loader

    path = tmp_path / f"large.{extension}"
    if extension == "pdf":
        make_pdf(path, ["123456", "789012"])
    else:
        make_docx(path, "123456789012")
    monkeypatch.setattr(loader, "MAX_EXTRACTED_CHARS", 10)
    with pytest.raises(ValueError, match="texto extraído"):
        load_file(str(path), path.name)


def test_rejects_pdf_with_too_many_pages(tmp_path, monkeypatch):
    import persistence.rag.loader as loader

    path = make_pdf(tmp_path / "pages.pdf", ["uno", "dos"])
    monkeypatch.setattr(loader, "MAX_PDF_PAGES", 1)
    with pytest.raises(ValueError, match="páginas"):
        load_file(str(path), path.name)


def test_load_file_with_coverage_is_one_based(tmp_path):
    """La cobertura cuenta desde 1; la metadata de PyPDFLoader sigue siendo 0-based."""
    pdf = make_pdf(tmp_path / "a.pdf", ["Texto p1", "", "Texto p3"])
    docs, coverage = load_file_with_coverage(str(pdf), "contrato.pdf")
    assert coverage == PdfCoverage(pages_total=3, empty_pages=[2])
    assert [doc.metadata["page"] for doc in docs] == [0, 1, 2]
    assert load_file(str(pdf), "contrato.pdf") == docs


async def test_pdf_coverage_all_pages_have_text(store: DocumentStore, tmp_path: Path):
    pdf = make_pdf(tmp_path / "a.pdf", ["Texto p1", "Texto p2", "Texto p3"])
    report = await store.add_file_with_report(str(pdf), "contrato.pdf", "t1")
    assert report.pages_total == 3
    assert report.empty_pages == []
    assert report.chunks == 3


async def test_pdf_coverage_reports_empty_page_and_keeps_the_rest(store: DocumentStore, tmp_path):
    """Una hoja sin texto se avisa pero no bloquea: las demás páginas se indexan."""
    pdf = make_pdf(tmp_path / "a.pdf", ["Texto p1", "", "Texto p3"])
    report = await store.add_file_with_report(str(pdf), "contrato.pdf", "t1")
    assert report.pages_total == 3
    assert report.empty_pages == [2]
    assert report.chunks == 2
    found = await store.search("texto", k=6, thread_id="t1")
    assert found and {r.metadata["page"] for r in found} <= {1, 3}
    # `add_file` mantiene el contrato anterior: solo la cantidad de chunks.
    assert await store.add_file(str(pdf), "contrato.pdf", "t1") == 2


async def test_pdf_coverage_reports_several_empty_pages(store: DocumentStore, tmp_path):
    pages = [f"Texto p{n}" for n in range(1, 11)]
    pages[3] = ""
    pages[6] = ""
    pdf = make_pdf(tmp_path / "a.pdf", pages)
    report = await store.add_file_with_report(str(pdf), "anexo.pdf")
    assert report.pages_total == 10
    assert report.empty_pages == [4, 7]
    assert report.chunks == 8


async def test_pdf_without_any_text_is_still_rejected(store: DocumentStore, tmp_path):
    pdf = make_pdf(tmp_path / "vacio.pdf", ["", "", ""])
    with pytest.raises(ValueError, match="No se pudo extraer texto"):
        await store.add_file_with_report(str(pdf), "vacio.pdf")


async def test_docx_has_no_page_coverage(store: DocumentStore, tmp_path):
    docx = make_docx(tmp_path / "b.docx", "Texto del docx")
    report = await store.add_file_with_report(str(docx), "informe.docx")
    assert report.pages_total is None
    assert report.empty_pages == []
    assert report.chunks >= 1


async def test_rejects_excess_chunks_without_replacing_existing(store, tmp_path, monkeypatch):
    import persistence.rag.store as store_module

    path = make_pdf(tmp_path / "a.pdf", ["contenido original"])
    await store.add_file(str(path), "a.pdf")
    make_pdf(path, ["una página", "otra página"])
    monkeypatch.setattr(store_module, "MAX_CHUNKS", 1)
    with pytest.raises(ValueError, match="fragmentos"):
        await store.add_file(str(path), "a.pdf")
    results = await store.search("original")
    assert len(results) == 1 and "original" in results[0].page_content


async def test_documents_are_scoped_by_thread(store: DocumentStore, tmp_path: Path):
    pdf = make_pdf(tmp_path / "a.pdf", ["Gatos en el tejado"])
    await store.add_file(str(pdf), "uno.pdf", "t1")
    await store.add_file(str(pdf), "uno.pdf", "t2")
    await store.add_file(str(pdf), "solo_t2.pdf", "t2")

    assert await store.list_sources("t1") == ["uno.pdf"]
    assert await store.list_sources("t2") == ["solo_t2.pdf", "uno.pdf"]
    assert await store.list_sources("t3") == []

    found = await store.search("gatos", k=10, thread_id="t1")
    assert found and {r.metadata["thread_id"] for r in found} == {"t1"}
    assert await store.search("gatos", k=10, thread_id="t3") == []

    # Borrar en una conversación no afecta el mismo nombre en otra.
    assert await store.delete_source("uno.pdf", "t1") >= 1
    assert await store.list_sources("t1") == []
    assert await store.list_sources("t2") == ["solo_t2.pdf", "uno.pdf"]


def test_where_filters_by_thread_and_selected_sources():
    from persistence.rag.store import _where

    assert _where("t1", sources=["a.pdf"]) == {
        "$and": [{"thread_id": "t1"}, {"source": {"$in": ["a.pdf"]}}]
    }
    assert _where(None, sources=["a.pdf", "b.pdf"]) == {"source": {"$in": ["a.pdf", "b.pdf"]}}
    assert _where("t1") == {"thread_id": "t1"}


async def test_search_scoped_to_selected_sources(store: DocumentStore, tmp_path: Path):
    a = make_pdf(tmp_path / "a.pdf", ["La propuesta A ofrece 30 dias de soporte"])
    b = make_pdf(tmp_path / "b.pdf", ["La propuesta B ofrece 45 dias de soporte"])
    await store.add_file(str(a), "propuesta_a.pdf", "t1")
    await store.add_file(str(b), "propuesta_b.pdf", "t1")

    solo_a = await store.search(
        "días de soporte", k=6, thread_id="t1", sources=["propuesta_a.pdf"]
    )
    assert solo_a and {r.metadata["source"] for r in solo_a} == {"propuesta_a.pdf"}
    assert all("30 dias" in r.page_content for r in solo_a)

    ambas = await store.search(
        "días de soporte", k=6, thread_id="t1", sources=["propuesta_a.pdf", "propuesta_b.pdf"]
    )
    assert {r.metadata["source"] for r in ambas} == {"propuesta_a.pdf", "propuesta_b.pdf"}

    # Sin `sources` (None) se consultan todos los documentos del hilo.
    todos = await store.search("dias de soporte", k=6, thread_id="t1")
    assert {r.metadata["source"] for r in todos} == {"propuesta_a.pdf", "propuesta_b.pdf"}


async def test_scoped_search_keeps_thread_isolation(store: DocumentStore, tmp_path: Path):
    a = make_pdf(tmp_path / "a.pdf", ["La propuesta A ofrece 30 dias de soporte"])
    otro = make_pdf(tmp_path / "o.pdf", ["Otro hilo: la propuesta A ofrece 90 dias"])
    await store.add_file(str(a), "propuesta_a.pdf", "t1")
    await store.add_file(str(otro), "propuesta_a.pdf", "t2")

    found = await store.search("propuesta dias", k=6, thread_id="t1", sources=["propuesta_a.pdf"])
    assert found and {r.metadata["thread_id"] for r in found} == {"t1"}
    assert all("90 dias" not in r.page_content for r in found)
    # Un archivo que no está en el hilo no aporta fragmentos.
    assert await store.search("dias", k=6, thread_id="t1", sources=["propuesta_b.pdf"]) == []



async def test_failed_replacement_preserves_previous_version(tmp_path: Path):
    """Un fallo de embeddings al re-subir conserva la versión previa y luego permite reintentar."""
    from unittest.mock import patch

    from persistence.rag.store import IndexingError

    embeddings = DeterministicFakeEmbedding(size=32)
    store = DocumentStore(embeddings, str(tmp_path / "chroma"))
    pdf = make_pdf(tmp_path / "a.pdf", ["El plazo de entrega es de 45 dias"])
    await store.add_file(str(pdf), "a.pdf", "t1")
    await store.add_file(str(pdf), "a.pdf", "t2")

    make_pdf(pdf, ["El plazo de entrega es de 60 dias"])
    with (
        patch.object(
            DeterministicFakeEmbedding,
            "embed_documents",
            side_effect=RuntimeError("embeddings caidos"),
        ),
        pytest.raises(IndexingError),
    ):
        await store.add_file(str(pdf), "a.pdf", "t1")

    for thread_id in ("t1", "t2"):
        assert await store.list_sources(thread_id) == ["a.pdf"]
        found = await store.search("plazo de entrega", k=6, thread_id=thread_id)
        assert found and all("45 dias" in chunk.page_content for chunk in found)

    # Reintento exitoso en t1: solo queda la versión nueva y t2 sigue intacto.
    await store.add_file(str(pdf), "a.pdf", "t1")
    t1 = await store.search("plazo de entrega", k=6, thread_id="t1")
    t2 = await store.search("plazo de entrega", k=6, thread_id="t2")
    assert t1 and all("60 dias" in chunk.page_content for chunk in t1)
    assert t2 and all("45 dias" in chunk.page_content for chunk in t2)


async def test_failed_write_removes_partial_chunks(tmp_path: Path):
    """Un fallo a mitad de escritura no deja chunks parciales ni borra la versión previa."""
    from persistence.rag.store import IndexingError

    store = DocumentStore(DeterministicFakeEmbedding(size=32), str(tmp_path / "chroma"))
    pdf = make_pdf(tmp_path / "a.pdf", ["La garantia cubre 24 meses"])
    await store.add_file(str(pdf), "a.pdf", "t1")
    db = store._db()
    real_upsert = db._collection.upsert

    def failing_upsert(**kwargs):
        partial = {
            **kwargs,
            "ids": kwargs["ids"][:1],
            "embeddings": kwargs["embeddings"][:1],
            "documents": kwargs["documents"][:1],
            "metadatas": kwargs["metadatas"][:1],
        }
        real_upsert(**partial)
        raise RuntimeError("disco lleno")

    make_pdf(pdf, ["La garantia cubre 36 meses"])
    db._collection.upsert = failing_upsert
    try:
        with pytest.raises(IndexingError):
            await store.add_file(str(pdf), "a.pdf", "t1")
    finally:
        db._collection.upsert = real_upsert

    assert await store.list_sources("t1") == ["a.pdf"]
    found = await store.search("garantia", k=6, thread_id="t1")
    assert found and all("24 meses" in chunk.page_content for chunk in found)


async def test_legacy_chunks_are_migrated_to_active_version(store: DocumentStore, tmp_path: Path):
    """Los chunks indexados antes de existir doc_version siguen siendo visibles y reemplazables."""
    from langchain_core.documents import Document

    from persistence.rag.store import LEGACY_VERSION

    pdf = make_pdf(tmp_path / "a.pdf", ["Contrato original de 45 dias"])
    stale = Document(page_content="Contrato original de 45 dias", metadata={"source": "a.pdf"})
    store._db().add_documents([stale])

    reopened = DocumentStore(store._embeddings, str(tmp_path / "chroma"))
    assert await reopened.list_sources() == ["a.pdf"]
    found = await reopened.search("contrato", k=6)
    assert found and found[0].metadata["doc_version"] == LEGACY_VERSION

    await reopened.add_file(str(pdf), "a.pdf")
    updated = await reopened.search("contrato", k=6)
    assert updated and updated[0].metadata["doc_version"] != LEGACY_VERSION


async def test_candidates_returns_scored_documents_and_respects_sources(
    store: DocumentStore, tmp_path: Path
):
    pdf_a = make_pdf(tmp_path / "a.pdf", ["Gatos en el tejado"])
    pdf_b = make_pdf(tmp_path / "b.pdf", ["Perros en el patio"])
    await store.add_file(str(pdf_a), "a.pdf", "t1")
    await store.add_file(str(pdf_b), "b.pdf", "t1")
    candidates = await store.candidates("gatos", k=20, thread_id="t1", sources=["a.pdf"])
    assert len(candidates) == 1
    doc, distance = candidates[0]
    assert doc.metadata["source"] == "a.pdf"
    assert isinstance(distance, float)
    assert await store.candidates("gatos", k=20, thread_id="t2") == []
