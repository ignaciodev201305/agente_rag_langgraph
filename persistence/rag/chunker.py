"""División de documentos en chunks con metadatos de fuente y página."""

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_SIZE = 800
CHUNK_OVERLAP = 100


def split_documents(docs: list[Document], source: str) -> list[Document]:
    """Parte los documentos en chunks y fija source, chunk_id y page (1-based, solo PDF)."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    chunks = splitter.split_documents(docs)
    for index, chunk in enumerate(chunks):
        page = chunk.metadata.get("page")
        chunk.metadata = {"source": source, "chunk_id": index}
        if isinstance(page, int):
            chunk.metadata["page"] = page + 1  # PyPDFLoader es 0-based; las citas usan 1-based
    return chunks
