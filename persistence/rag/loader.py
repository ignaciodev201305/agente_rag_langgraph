"""Carga de archivos PDF y DOCX como documentos de LangChain."""

import os

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader
from langchain_core.documents import Document


def load_file(path: str, original_name: str) -> list[Document]:
    """Carga un .pdf o .docx; la extensión se toma del nombre original."""
    name = os.path.basename(original_name)
    ext = os.path.splitext(name)[1].lower()
    if ext == ".pdf":
        return PyPDFLoader(path).load()
    if ext == ".docx":
        return Docx2txtLoader(path).load()
    raise ValueError(f"Formato no soportado: '{ext}'. Solo se aceptan archivos .pdf y .docx.")
