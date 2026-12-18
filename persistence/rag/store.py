"""Almacén vectorial de documentos sobre Chroma (operaciones async vía to_thread)."""

import asyncio
import os
import threading

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from persistence.rag.chunker import split_documents
from persistence.rag.loader import load_file

DEFAULT_COLLECTION = "documentos"
FETCH_K = 20
LAMBDA_MULT = 0.7
MAX_CHUNKS = 2_000


def _clean_source(source: str) -> str:
    """Normaliza el source a su basename y rechaza vacíos."""
    name = os.path.basename(source.strip())
    if not name:
        raise ValueError("El nombre de la fuente no puede estar vacío.")
    return name


def _where(thread_id: str | None, source: str | None = None) -> dict | None:
    """Filtro de Chroma por conversación y, opcionalmente, por archivo."""
    clauses: list[dict] = [{"thread_id": thread_id}] if thread_id is not None else []
    if source is not None:
        clauses.append({"source": source})
    if len(clauses) > 1:
        return {"$and": clauses}
    return clauses[0] if clauses else None


class DocumentStore:
    """Envuelve Chroma: alta, listado, borrado por source y búsqueda MMR.

    Los documentos pertenecen a una conversación (`thread_id` en la metadata de cada
    chunk) y todas las operaciones se acotan a ella. Con `thread_id=None` operan sin
    filtro (lo usan los tests y los evals). La alta y el borrado operan solo sobre la
    colección por defecto; `search` sí acepta otra colección.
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
            return self._chroma[name]

    def _source_ids(self, source: str, thread_id: str | None) -> list[str]:
        """Ids de los chunks de un source dentro de la conversación."""
        return self._db().get(where=_where(thread_id, source), include=["metadatas"])["ids"]

    def _add_file(self, path: str, original_name: str, thread_id: str | None) -> int:
        source = _clean_source(original_name)
        chunks = split_documents(load_file(path, source), source)
        if not chunks:
            raise ValueError(f"No se pudo extraer texto de '{source}'.")
        if len(chunks) > MAX_CHUNKS:
            raise ValueError(f"El documento supera el máximo de {MAX_CHUNKS} fragmentos.")
        if thread_id is not None:
            for chunk in chunks:
                chunk.metadata["thread_id"] = thread_id
        with self._lock:
            db = self._db()
            old_ids = self._source_ids(source, thread_id)
            if old_ids:
                db.delete(ids=old_ids)  # re-subir reemplaza, no duplica
            db.add_documents(chunks)
        return len(chunks)

    def _list_sources(self, thread_id: str | None) -> list[str]:
        found = self._db().get(where=_where(thread_id), include=["metadatas"])
        metadatas = found["metadatas"] or []
        return sorted({m["source"] for m in metadatas if m and "source" in m})

    def _delete_source(self, source: str, thread_id: str | None) -> int:
        with self._lock:
            ids = self._source_ids(_clean_source(source), thread_id)
            if ids:
                self._db().delete(ids=ids)
        return len(ids)

    def _search(
        self, query: str, k: int, collection: str | None, thread_id: str | None
    ) -> list[Document]:
        return self._db(collection).max_marginal_relevance_search(
            query, k=k, fetch_k=FETCH_K, lambda_mult=LAMBDA_MULT, filter=_where(thread_id)
        )

    async def add_file(self, path: str, original_name: str, thread_id: str | None = None) -> int:
        """Indexa un archivo en la conversación y devuelve los chunks agregados.

        Re-subir un archivo con el mismo nombre en la misma conversación reemplaza el anterior.
        """
        return await asyncio.to_thread(self._add_file, path, original_name, thread_id)

    async def list_sources(self, thread_id: str | None = None) -> list[str]:
        """Lista los nombres de archivo indexados en la conversación."""
        return await asyncio.to_thread(self._list_sources, thread_id)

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
    ) -> list[Document]:
        """Busca chunks relevantes con MMR, solo entre los de la conversación."""
        return await asyncio.to_thread(self._search, query, k, collection, thread_id)
