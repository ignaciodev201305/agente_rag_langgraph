"""Contexto de ejecución inyectado a las tools (`context_schema`), invisible al modelo."""

from dataclasses import dataclass


@dataclass
class AgentContext:
    """Usuario, colección documental, conversación y modelo elegido para una corrida."""

    user_id: str = "local"
    collection: str = "documentos"
    # Conversación de la corrida: las búsquedas en documentos se acotan a sus archivos.
    thread_id: str | None = None
    model_id: str | None = None
    # Nombres de los archivos indexados; la API los completa para no hacer I/O en el prompt.
    available_sources: tuple[str, ...] = ()
