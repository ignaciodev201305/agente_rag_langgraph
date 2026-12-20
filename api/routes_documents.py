"""Rutas de documentos: adjuntos por conversación (subida, listado, borrado) e informes DOCX."""

import asyncio
import logging
import os
import tempfile
import uuid
from pathlib import Path

import openai
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from api.security import MAX_UPLOAD_FILES, require_api_key
from persistence.docx_export import read_docx_title, resolve_docx, suggested_filename
from persistence.rag.store import IndexingError
from schemas import DocumentList, RejectedFile, UploadedFile, UploadResult

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])

READ_CHUNK_BYTES = 1024 * 1024
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Extensión permitida y firma mágica que debe tener el archivo.
SIGNATURES = {".pdf": b"%PDF-", ".docx": b"PK\x03\x04"}
PROCESS_ERROR = "No se pudo procesar el archivo (vacío, dañado o sin texto)."
RATE_LIMIT_ERROR = "El servicio de embeddings está saturado. Probá de nuevo en unos segundos."
PROVIDER_ERROR = "Falló el servicio de embeddings. Probá de nuevo más tarde."
INDEXING_ERROR = "No se pudo guardar el documento indexado. Se mantuvo la versión anterior."
# Cuántas páginas vacías se enumeran antes de resumir el resto como "y N más".
MAX_LISTED_EMPTY_PAGES = 10


def _page_numbers(pages: list[int]) -> str:
    """Lista legible y acotada: `4 y 7`, o `1, 2, … y 7 más` con muchas páginas."""
    listed = [str(page) for page in pages[:MAX_LISTED_EMPTY_PAGES]]
    remaining = len(pages) - len(listed)
    if remaining:
        return f"{', '.join(listed)} y {remaining} más"
    return f"{', '.join(listed[:-1])} y {listed[-1]}" if len(listed) > 1 else listed[0]


def coverage_warning(pages_total: int | None, empty_pages: list[int]) -> str | None:
    """Aviso para el usuario cuando un PDF tuvo páginas sin texto extraíble."""
    if not pages_total or not empty_pages:
        return None
    noun = "la página" if len(empty_pages) == 1 else "las páginas"
    return (
        f"Se extrajo texto de {pages_total - len(empty_pages)} de {pages_total} páginas. "
        f"Sin texto extraíble en {noun} {_page_numbers(empty_pages)}."
    )


def _clean_name(filename: str | None) -> str:
    """Nombre sin directorios (acepta separadores de ambos sistemas); vacío si no sirve."""
    name = os.path.basename((filename or "").replace("\\", "/")).strip()
    return "" if name in (".", "..") else name


async def _save_upload(file: UploadFile, suffix: str, signature: bytes, max_bytes: int, dest: Path):
    """Copia el upload a `dest` por chunks; devuelve el motivo de rechazo o None si está bien."""
    size = 0
    with dest.open("wb") as out:
        while chunk := await file.read(READ_CHUNK_BYTES):
            if size == 0 and not chunk.startswith(signature):
                return f"El contenido no es un archivo {suffix} válido."
            size += len(chunk)
            if size > max_bytes:
                return f"Supera el tope de {max_bytes // (1024 * 1024)} MB."
            await asyncio.to_thread(out.write, chunk)
    return None if size else "El archivo está vacío."


@router.post("/threads/{thread_id}/documents", response_model=UploadResult)
async def upload_documents(
    thread_id: uuid.UUID, files: list[UploadFile], request: Request
) -> UploadResult:
    """Adjunta PDF o DOCX a una conversación; devuelve los procesados y los rechazados.

    La conversación puede no existir todavía: el cliente genera su id antes del primer mensaje.
    """
    thread = str(thread_id)
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"Máximo {MAX_UPLOAD_FILES} archivos")
    state = request.app.state
    max_bytes = state.settings.max_upload_mb * 1024 * 1024
    done: list[UploadedFile] = []
    rejected: list[RejectedFile] = []
    for upload in files:
        name = _clean_name(upload.filename)
        suffix = os.path.splitext(name)[1].lower()
        if not name:
            rejected.append(RejectedFile(name="", reason="Nombre de archivo vacío."))
            continue
        if suffix not in SIGNATURES:
            rejected.append(RejectedFile(name=name, reason="Solo se aceptan .pdf y .docx."))
            continue
        # mkstemp crea el archivo; el `finally` lo borra pase lo que pase.
        fd, tmp_name = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            reason = await _save_upload(upload, suffix, SIGNATURES[suffix], max_bytes, tmp)
            if reason is not None:
                rejected.append(RejectedFile(name=name, reason=reason))
                continue
            try:
                indexed = await state.store.add_file_with_report(str(tmp), name, thread)
            except openai.RateLimitError:
                # El archivo está bien: el proveedor de embeddings cortó por cuota.
                logger.warning("Embeddings con rate limit al indexar un archivo subido")
                rejected.append(RejectedFile(name=name, reason=RATE_LIMIT_ERROR))
                continue
            except openai.APIError:
                logger.exception("Falló el proveedor de embeddings al indexar un archivo")
                rejected.append(RejectedFile(name=name, reason=PROVIDER_ERROR))
                continue
            except IndexingError:
                logger.exception("Falló la escritura del documento indexado")
                rejected.append(RejectedFile(name=name, reason=INDEXING_ERROR))
                continue
            except Exception:
                logger.exception("No se pudo indexar un archivo subido")
                rejected.append(RejectedFile(name=name, reason=PROCESS_ERROR))
                continue
            done.append(
                UploadedFile(
                    name=name,
                    chunks=indexed.chunks,
                    pages_total=indexed.pages_total,
                    empty_pages=indexed.empty_pages,
                    warning=coverage_warning(indexed.pages_total, indexed.empty_pages),
                )
            )
        finally:
            tmp.unlink(missing_ok=True)
            await upload.close()
    return UploadResult(files=done, rejected=rejected)


@router.get("/threads/{thread_id}/documents", response_model=DocumentList)
async def list_documents(thread_id: uuid.UUID, request: Request) -> DocumentList:
    """Lista los archivos adjuntos a una conversación y la versión activa de cada uno."""
    store = request.app.state.store
    return DocumentList(
        sources=await store.list_sources(str(thread_id)),
        versions=await store.active_versions(str(thread_id)),
    )


@router.delete("/threads/{thread_id}/documents/{source}")
async def delete_document(
    thread_id: uuid.UUID, source: str, request: Request
) -> dict[str, str | int]:
    """Borra un archivo de una conversación por su nombre; 404 si no había nada."""
    if _clean_name(source) != source or len(source) > 255:
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido")
    deleted = await request.app.state.store.delete_source(source, str(thread_id))
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Documento no encontrado")
    return {"source": source, "chunks_deleted": deleted}


@router.get("/documents/generated/{document_id}")
async def download_generated(document_id: str, request: Request) -> FileResponse:
    """Descarga un informe DOCX generado; 400 si el id no es un UUID, 404 si no existe o venció."""
    settings = request.app.state.settings
    try:
        path = resolve_docx(document_id, settings.docx_dir, settings.docx_ttl_hours)
    except ValueError:
        raise HTTPException(status_code=400, detail="Id de documento inválido") from None
    if path is None:
        raise HTTPException(status_code=404, detail="Documento no encontrado o vencido")
    title = await asyncio.to_thread(read_docx_title, path)
    return FileResponse(path, media_type=DOCX_MEDIA_TYPE, filename=suggested_filename(title))
