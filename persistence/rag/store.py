"""Almacén vectorial de documentos sobre Chroma (operaciones async vía to_thread).

Cada indexación de un archivo crea una *versión* (``doc_version``) y sus chunks nacen
inactivos. La versión nueva se activa recién cuando terminó de escribirse y solo entonces
se borran los chunks de la versión anterior. Así, un fallo al calcular embeddings o al
escribir en Chroma nunca deja al usuario sin el archivo que ya tenía.
"""

import asyncio
import logging
import os
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

import openai
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from persistence.rag.chunker import split_documents
from persistence.rag.loader import load_file_with_coverage

logger = logging.getLogger(__name__)

DEFAULT_COLLECTION = "documentos"
FETCH_K = 20
LAMBDA_MULT = 0.7
MAX_CHUNKS = 2_000
# `active` en la metadata de cada chunk: los recién escritos no se buscan hasta activarse.
ACTIVE = "1"
PENDING = "0"
# Versión asignada a los chunks indexados antes de que existiera `doc_version`. Ordena
# antes que cualquier versión nueva, así que pierde frente a una re-indexación.
LEGACY_VERSION = "0" * 16


class IndexingError(RuntimeError):
    """Falló la escritura o activación de una versión; la versión previa no se tocó."""


@dataclass
class IndexResult:
    """Lo que dejó una indexación: chunks escritos y cobertura de páginas (solo PDF)."""

    chunks: int
    # None en los DOCX, que no tienen páginas.
    pages_total: int | None = None
    # Páginas del PDF sin texto extraíble, 1-based.
    empty_pages: list[int] = field(default_factory=list)


def new_version() -> str:
    """Identificador de versión ordenable por tiempo e irrepetible (nuevo = mayor)."""
    return f"{time.time_ns():016x}-{uuid.uuid4().hex[:8]}"


def _clean_source(source: str) -> str:
    """Nombre base sin rutas ni vacíos: impide colisiones o borrados fuera de lugar."""
    name = os.path.basename(source.replace("\\", "/")).strip()
    if not name or name in (".", ".."):
        raise ValueError(f"Nombre de archivo inválido: {source!r}")
    return name


def _where(
    thread_id: str | None,
    source: str | None = None,
    sources: Sequence[str] | None = None,
) -> dict | None:
    """Filtro de Chroma por conversación y, opcionalmente, por uno o varios archivos."""
    clauses: list[dict] = [{"thread_id": thread_id}] if thread_id is not None else []
    if source is not None:
        clauses.append({"source": source})
    elif sources:
        clauses.append({"source": {"$in": list(sources)}})
    if len(clauses) > 1:
        return {"$and": clauses}
    return clauses[0] if clauses else None


class DocumentStore:
    """Wrapper minimalista de Chroma con persistencia local.

    Los documentos pertenecen a una conversación (`thread_id` en la metadata de cada
    chunk) y todas las operaciones se acotan a ella. Con `thread_id=None` operan sin
    filtro (lo usan los tests y los evals). La alta y el borrado operan solo sobre la
    colección por defecto; la búsqueda y los candidatos sí aceptan otra colección.

    El reemplazo de un archivo es atómico por `(thread_id, source)`: se escribe la
    versión nueva, se activa y recién después se borra la anterior. La búsqueda solo ve
    la versión activa más nueva de cada archivo, así que tampoco se mezclan versiones
    mientras dura el reemplazo.
    """

    def __init__(
        self,
        embeddings: Embeddings,
        persist_dir: str,
        collection_name: str = DEFAULT_COLLECTION,
    ) -> None:
        self._embeddings = embeddings
        self._persist_dir = persist_dir
        self._default = collection_name
        self._chroma: dict[str, Chroma] = {}
        # Colecciones a las que ya se les asignó versión a los chunks anteriores.
        self._migrated: set[str] = set()
        # Serializa altas, borrados y creación de colecciones entre hilos.
        self._lock = threading.RLock()

    def _db(self, collection: str | None = None) -> Chroma:
        """Devuelve (creando si hace falta) el Chroma de la colección."""
        name = collection or self._default
        with self._lock:
            if name not in self._chroma:
                self._chroma[name] = Chroma(
                    collection_name=name,
                    embedding_function=self._embeddings,
                    persist_directory=self._persist_dir,
                )
            if name not in self._migrated:
                self._migrated.add(name)
                self._assign_legacy_versions(self._chroma[name])
            return self._chroma[name]

    def _assign_legacy_versions(self, db: Chroma) -> None:
        """Marca como activos los chunks indexados antes de existir `doc_version`.

        Sin esto, los documentos ya indexados quedarían fuera de la búsqueda (que filtra
        por versión). Un fallo se loguea y no rompe el arranque.
        """
        try:
            found = db.get(include=["metadatas"])
            ids: list[str] = []
            metadatas: list[dict] = []
            for chunk_id, metadata in zip(found["ids"], found["metadatas"] or [], strict=True):
                if not metadata or "doc_version" in metadata:
                    continue
                ids.append(chunk_id)
                metadatas.append({**metadata, "doc_version": LEGACY_VERSION, "active": ACTIVE})
            if ids:
                db._collection.update(ids=ids, metadatas=metadatas)
                logger.info("Se marcaron %d chunks anteriores como versión activa", len(ids))
        except Exception:
            logger.exception("No se pudieron versionar los chunks anteriores al cambio")

    @staticmethod
    def _update_metadata(ids: list[str], metadatas: list[dict], db: Chroma) -> None:
        """Actualiza la metadata de chunks existentes en la colección de Chroma."""
        db._collection.update(ids=ids, metadatas=metadatas)

    def _source_ids(self, source: str, thread_id: str | None) -> list[str]:
        """Ids de los chunks de un source dentro de la conversación."""
        return self._db().get(where=_where(thread_id, source), include=["metadatas"])["ids"]

    def _active_versions(
        self,
        thread_id: str | None,
        collection: str | None,
        sources: Sequence[str] | None = None,
    ) -> dict[str, str | None]:
        """Versión activa más nueva por archivo según la metadata de la colección."""
        allowed = set(sources) if sources is not None else None
        found = self._db(collection).get(
            where=_where(thread_id, sources=sources), include=["metadatas"]
        )
        active: dict[str, str | None] = {}
        for metadata in found["metadatas"] or []:
            if not metadata or metadata.get("active") == PENDING:
                continue
            source = metadata.get("source")
            if not source:
                continue
            if allowed is not None and source not in allowed:
                continue
            version = metadata.get("doc_version")
            current = active.get(source)
            is_newer = version is not None and (current is None or version > current)
            if source not in active or is_newer:
                active[source] = version
        return active

    def _search_filter(
        self,
        thread_id: str | None,
        collection: str | None,
        sources: Sequence[str] | None = None,
    ) -> tuple[bool, dict | None]:
        """Devuelve `(has_active, filtro)` para buscar solo versiones activas.

        Si no hay ningún archivo activo que coincida con el alcance, `has_active` es False
        y la búsqueda puede devolver `[]` directamente sin consultar a Chroma.
        """
        active = self._active_versions(thread_id, collection, sources=sources)
        if not active:
            return False, None
        clauses = [
            {"$and": [{"source": source}, {"doc_version": version}]}
            if version is not None
            else {"source": source}
            for source, version in sorted(active.items())
        ]
        version_clause = clauses[0] if len(clauses) == 1 else {"$or": clauses}
        thread_clause = _where(thread_id)
        if thread_clause is None:
            return True, version_clause
        return True, {"$and": [thread_clause, version_clause]}

    def _discard(self, ids: list[str], db: Chroma) -> None:
        """Borra los chunks de una indexación fallida sin tapar el error original."""
        try:
            db.delete(ids=ids)
        except Exception:
            logger.warning("Quedaron %d chunks de una versión fallida", len(ids), exc_info=True)

    def _add_file(self, path: str, original_name: str, thread_id: str | None) -> IndexResult:
        source = _clean_source(original_name)
        documents, coverage = load_file_with_coverage(path, source)
        chunks = split_documents(documents, source)
        if not chunks:
            raise ValueError(f"No se pudo extraer texto de '{source}'.")
        if len(chunks) > MAX_CHUNKS:
            raise ValueError(f"El documento supera el máximo de {MAX_CHUNKS} fragmentos.")
        version = new_version()
        for chunk in chunks:
            chunk.metadata["doc_version"] = version
            chunk.metadata["active"] = PENDING
            if thread_id is not None:
                chunk.metadata["thread_id"] = thread_id
            chunk.id = f"{version}:{chunk.metadata['chunk_id']}"
        ids = [str(chunk.id) for chunk in chunks]
        with self._lock:
            db = self._db()
            previous_ids = self._source_ids(source, thread_id)
            # Primero la versión nueva: si falla el cálculo de embeddings o la escritura,
            # la anterior sigue activa y el archivo no desaparece de la conversación.
            try:
                db.add_documents(chunks)
            except openai.APIError:
                self._discard(ids, db)
                raise
            except Exception as exc:
                self._discard(ids, db)
                raise IndexingError(f"No se pudo indexar '{source}'.") from exc
            try:
                self._update_metadata(
                    ids, [{**chunk.metadata, "active": ACTIVE} for chunk in chunks], db
                )
            except Exception as exc:
                self._discard(ids, db)
                raise IndexingError(f"No se pudo activar la versión nueva de '{source}'.") from exc
            # Con la versión nueva activa, la búsqueda ya resuelve la más nueva: si el
            # borrado falla, los chunks viejos quedan huérfanos pero invisibles.
            if previous_ids:
                try:
                    db.delete(ids=previous_ids)
                except Exception:
                    logger.warning(
                        "No se pudieron borrar los chunks anteriores de '%s'", source, exc_info=True
                    )
        return IndexResult(
            chunks=len(chunks),
            pages_total=coverage.pages_total if coverage is not None else None,
            empty_pages=list(coverage.empty_pages) if coverage is not None else [],
        )

    def _list_sources(self, thread_id: str | None) -> list[str]:
        found = self._db().get(where=_where(thread_id), include=["metadatas"])
        metadatas = found["metadatas"] or []
        return sorted(
            {m["source"] for m in metadatas if m and m.get("active") != PENDING and "source" in m}
        )

    def _delete_source(self, source: str, thread_id: str | None) -> int:
        with self._lock:
            ids = self._source_ids(_clean_source(source), thread_id)
            if ids:
                self._db().delete(ids=ids)
        return len(ids)

    def _search(
        self,
        query: str,
        k: int,
        collection: str | None,
        thread_id: str | None,
        sources: Sequence[str] | None = None,
    ) -> list[Document]:
        if sources is not None and not sources:
            # Restringir a ninguna fuente no puede devolver nada; evita un `$in` vacío.
            return []
        has_active, search_filter = self._search_filter(thread_id, collection, sources=sources)
        if not has_active:
            return []
        return self._db(collection).max_marginal_relevance_search(
            query,
            k=k,
            fetch_k=FETCH_K,
            lambda_mult=LAMBDA_MULT,
            filter=search_filter,
        )

    def _candidates(
        self,
        query: str,
        k: int,
        collection: str | None,
        thread_id: str | None,
        sources: Sequence[str] | None = None,
    ) -> list[tuple[Document, float]]:
        if sources is not None and not sources:
            return []
        has_active, search_filter = self._search_filter(thread_id, collection, sources=sources)
        if not has_active:
            return []
        return self._db(collection).similarity_search_with_score(
            query, k=k, filter=search_filter
        )

    async def add_file_with_report(
        self, path: str, original_name: str, thread_id: str | None = None
    ) -> IndexResult:
        """Indexa un archivo y devuelve los chunks y la cobertura de páginas del PDF.

        Re-subir un archivo con el mismo nombre en la misma conversación reemplaza el
        anterior. Si falla la indexación, la versión anterior queda intacta.
        """
        return await asyncio.to_thread(self._add_file, path, original_name, thread_id)

    async def add_file(self, path: str, original_name: str, thread_id: str | None = None) -> int:
        """Indexa un archivo en la conversación y devuelve los chunks agregados."""
        report = await self.add_file_with_report(path, original_name, thread_id)
        return report.chunks

    async def list_sources(self, thread_id: str | None = None) -> list[str]:
        """Lista los nombres de archivo indexados en la conversación."""
        return await asyncio.to_thread(self._list_sources, thread_id)

    async def active_versions(self, thread_id: str | None = None) -> dict[str, str | None]:
        """Versión activa de cada archivo de la conversación (`doc_version` o None).

        El cliente la compara con la `doc_version` de una cita para avisar que el archivo
        cambió o ya no está en el hilo.
        """
        return await asyncio.to_thread(self._active_versions, thread_id, None)

    async def delete_source(self, source: str, thread_id: str | None = None) -> int:
        """Borra los chunks de un source de la conversación y devuelve cuántos borró."""
        return await asyncio.to_thread(self._delete_source, source, thread_id)

    async def search(
        self,
        query: str,
        k: int = 6,
        *,
        collection: str | None = None,
        thread_id: str | None = None,
        sources: Sequence[str] | None = None,
    ) -> list[Document]:
        """Busca chunks relevantes con MMR, solo entre los de la conversación.

        Con `sources` (lista no vacía) la búsqueda se acota a esos archivos del hilo.
        """
        return await asyncio.to_thread(self._search, query, k, collection, thread_id, sources)

    async def candidates(
        self,
        query: str,
        k: int = FETCH_K,
        *,
        collection: str | None = None,
        thread_id: str | None = None,
        sources: Sequence[str] | None = None,
    ) -> list[tuple[Document, float]]:
        """Devuelve los `k` chunks más similares con su distancia, sin la selección MMR.

        Son los candidatos que entran en juego antes de MMR: sirve para distinguir un fallo
        de recuperación (el pasaje no está entre ellos) de uno de selección.
        """
        return await asyncio.to_thread(
            self._candidates, query, k, collection, thread_id, sources
        )
