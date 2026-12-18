"""Tests del pipeline RAG con embeddings falsos y Chroma temporal (sin red)."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document as DocxDocument
from langchain_core.embeddings import DeterministicFakeEmbedding

from persistence.rag.loader import load_file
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
