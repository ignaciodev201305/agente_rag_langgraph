"""Carga de archivos PDF y DOCX como documentos de LangChain."""

import os
from zipfile import BadZipFile, ZipFile

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader
from langchain_core.documents import Document

MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_DOCX_ENTRIES = 1_000
MAX_PDF_PAGES = 500
MAX_EXTRACTED_CHARS = 2_000_000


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


def load_file(path: str, original_name: str) -> list[Document]:
    """Carga un .pdf o .docx; la extensión se toma del nombre original."""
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
    for doc in documents:
        if ext == ".pdf" and len(result) >= MAX_PDF_PAGES:
            raise ValueError(f"El PDF supera el máximo de {MAX_PDF_PAGES} páginas.")
        total_chars += len(doc.page_content)
        if total_chars > MAX_EXTRACTED_CHARS:
            raise ValueError("El texto extraído supera el máximo permitido.")
        result.append(doc)
    return result
