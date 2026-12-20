"""Carga de archivos PDF y DOCX como documentos de LangChain."""

import os
from dataclasses import dataclass, field
from zipfile import BadZipFile, ZipFile

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader
from langchain_core.documents import Document

MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_DOCX_ENTRIES = 1_000
MAX_PDF_PAGES = 500
MAX_EXTRACTED_CHARS = 2_000_000


@dataclass
class PdfCoverage:
    """Qué páginas de un PDF traían texto y cuáles no (números 1-based).

    Una página cuenta como sin texto solo si `page_content.strip()` queda vacío: un
    encabezado mínimo sigue siendo texto y no se reporta.
    """

    pages_total: int
    empty_pages: list[int] = field(default_factory=list)


def _check_docx(path: str) -> None:
    """Rechaza archivos ZIP demasiado grandes antes de descomprimir el DOCX."""
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_DOCX_ENTRIES:
                raise ValueError(f"El DOCX supera el máximo de {MAX_DOCX_ENTRIES} entradas.")
            if sum(entry.file_size for entry in entries) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ValueError("El DOCX supera el tamaño máximo descomprimido permitido.")
    except BadZipFile as exc:
        raise ValueError("El DOCX no es un archivo ZIP válido.") from exc


def load_file_with_coverage(
    path: str, original_name: str
) -> tuple[list[Document], PdfCoverage | None]:
    """Carga un .pdf o .docx y, en los PDF, qué páginas quedaron sin texto.

    La cobertura es None en los DOCX, que no tienen páginas. Las páginas reportadas
    empiezan en 1: coinciden con las citas (`p. 1`, `p. 2`), no con el índice 0-based
    de `PyPDFLoader`.
    """
    name = os.path.basename(original_name)
    ext = os.path.splitext(name)[1].lower()
    if ext == ".pdf":
        documents = PyPDFLoader(path).lazy_load()
    elif ext == ".docx":
        _check_docx(path)
        documents = Docx2txtLoader(path).lazy_load()
    else:
        raise ValueError(f"Formato no soportado: '{ext}'. Solo se aceptan archivos .pdf y .docx.")

    result: list[Document] = []
    total_chars = 0
    coverage = PdfCoverage(pages_total=0) if ext == ".pdf" else None
    for position, doc in enumerate(documents, start=1):
        if ext == ".pdf" and len(result) >= MAX_PDF_PAGES:
            raise ValueError(f"El PDF supera el máximo de {MAX_PDF_PAGES} páginas.")
        total_chars += len(doc.page_content)
        if total_chars > MAX_EXTRACTED_CHARS:
            raise ValueError("El texto extraído supera el máximo permitido.")
        result.append(doc)
        if coverage is not None:
            page = doc.metadata.get("page")
            number = page + 1 if isinstance(page, int) else position
            coverage.pages_total = max(coverage.pages_total, number)
            if not doc.page_content.strip():
                coverage.empty_pages.append(number)
    return result, coverage


def load_file(path: str, original_name: str) -> list[Document]:
    """Carga un .pdf o .docx; la extensión se toma del nombre original."""
    return load_file_with_coverage(path, original_name)[0]
