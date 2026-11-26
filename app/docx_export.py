"""Exporta un DocumentModel a `.docx` en disco, con id UUID y vencimiento por TTL."""

import asyncio
import os
import re
import time
import uuid
from pathlib import Path

from docx import Document

from app.schemas import DocumentModel

MAX_FILENAME_LEN = 80


def _write_docx(doc: DocumentModel, path: Path) -> None:
    """Escribe el informe en `path` de forma atómica (temporal + `os.replace`)."""
    document = Document()
    document.add_heading(doc.title, level=1)
    document.add_heading("Objetivo", level=2)
    document.add_paragraph(doc.objective)
    for section in doc.sections:
        document.add_heading(section.title, level=2)
        for paragraph in section.paragraphs:
            document.add_paragraph(paragraph.text)
    tmp = path.with_name(f"{path.name}.tmp")
    try:
        # Se guarda a un file object: python-docx no exige la extensión `.docx`.
        with tmp.open("wb") as handle:
            document.save(handle)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


async def export_docx(doc: DocumentModel, docx_dir: Path, document_id: str | None = None) -> str:
    """Genera el `.docx` en `docx_dir` y devuelve su id (UUID).

    Con `document_id` un reintento sobrescribe el mismo archivo (escritura atómica).
    """
    docx_dir.mkdir(parents=True, exist_ok=True)
    document_id = str(uuid.UUID(document_id)) if document_id else str(uuid.uuid4())
    await asyncio.to_thread(_write_docx, doc, docx_dir / f"{document_id}.docx")
    return document_id


def _is_expired(mtime: float, ttl_hours: int) -> bool:
    return time.time() - mtime > ttl_hours * 3600


def resolve_docx(document_id: str, docx_dir: Path, ttl_hours: int) -> Path | None:
    """Devuelve la ruta del DOCX si existe y no venció; ValueError si el id no es un UUID."""
    canonical = str(uuid.UUID(document_id))  # lanza ValueError
    path = docx_dir / f"{canonical}.docx"
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        return None
    return None if _is_expired(mtime, ttl_hours) else path


def cleanup_expired(docx_dir: Path, ttl_hours: int) -> int:
    """Borra los DOCX y `.docx.tmp` vencidos según su mtime; devuelve cuántos borró."""
    removed = 0
    if not docx_dir.is_dir():
        return removed
    for path in [*docx_dir.glob("*.docx"), *docx_dir.glob("*.docx.tmp")]:
        try:
            if _is_expired(path.stat().st_mtime, ttl_hours):
                path.unlink()
                removed += 1
        except FileNotFoundError:
            continue
    return removed


def suggested_filename(title: str) -> str:
    """Nombre de descarga sugerido: sin separadores de ruta ni caracteres raros."""
    slug = re.sub(r"[^\w\-]+", "_", title, flags=re.UNICODE).strip("_.")
    return f"{slug[:MAX_FILENAME_LEN] or 'informe'}.docx"


def read_docx_title(path: Path) -> str:
    """Lee el título (primer párrafo, el heading de nivel 1) de un DOCX exportado.

    Evita guardar el título aparte; devuelve "informe" si no se puede leer.
    """
    try:
        paragraphs = Document(str(path)).paragraphs
        return paragraphs[0].text if paragraphs else "informe"
    except Exception:
        return "informe"
