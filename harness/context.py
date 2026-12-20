"""Contexto de ejecución inyectado a las tools (`context_schema`), invisible al modelo."""

from dataclasses import dataclass, field

from schemas import Citation


@dataclass
class AgentContext:
    """Usuario, colección documental, conversación y modelo elegido para una corrida."""

    user_id: str = "local"
    collection: str = "documentos"
    # Conversación de la corrida: las búsquedas en documentos se acotan a sus archivos.
    thread_id: str | None = None
    model_id: str | None = None
    # Archivos en alcance en el turno (todos los del hilo o el subconjunto elegido); la API
    # los completa para no hacer I/O en el prompt.
    available_sources: tuple[str, ...] = ()
    # Subconjunto elegido por el usuario para este turno; None significa "todos" y solo
    # `buscar_documentos` lo usa para acotar la búsqueda.
    selected_sources: tuple[str, ...] | None = None
    # Colector de los pasajes que devolvió `buscar_documentos` en el turno: de acá salen las
    # citas de la respuesta. Es una lista mutable porque la comparten las tools (también las
    # de los subagentes del modo deep) y el grafo; la vacía el grafo al cerrar el turno.
    citations: list[Citation] = field(default_factory=list)
