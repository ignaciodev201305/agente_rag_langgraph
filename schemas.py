"""Esquemas Pydantic: DocumentModel (informe) y los de la API."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator


class Paragraph(BaseModel):
    """Un párrafo de texto de una sección."""

    text: str = Field(description="Texto del párrafo, en español y sin formato markdown.")


class Section(BaseModel):
    """Una sección del informe con su título y párrafos."""

    title: str = Field(description="Título de la sección.")
    paragraphs: list[Paragraph] = Field(description="Párrafos de la sección, en orden.")


class DocumentModel(BaseModel):
    """Informe estructurado que se exporta a DOCX."""

    title: str = Field(description="Título del informe.")
    objective: str = Field(description="Objetivo del informe en una o dos oraciones.")
    sections: list[Section] = Field(description="Secciones del informe; al menos una.")

    @field_validator("title", "objective")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        """Rechaza textos vacíos o solo espacios."""
        if not value.strip():
            raise ValueError("no puede estar vacío")
        return value

    @field_validator("sections")
    @classmethod
    def _has_sections(cls, value: list[Section]) -> list[Section]:
        """Exige al menos una sección."""
        if not value:
            raise ValueError("debe tener al menos una sección")
        return value


MAX_QUERY_CHARS = 4000
MAX_SOURCES = 50
MAX_SOURCE_NAME_CHARS = 255


class ChatRequest(BaseModel):
    """Pedido de chat; `model` aplica solo al modo fast (el deep lo ignora)."""

    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS)
    ]
    mode: Literal["fast", "deep"] = "fast"
    thread_id: str | None = None
    model: str | None = None
    stream: bool = True
    # None (u omitido) consulta todos los documentos del hilo; una lista acota la búsqueda
    # documental a esos archivos. La API valida que existan en la conversación.
    sources: list[str] | None = None

    @field_validator("thread_id")
    @classmethod
    def _valid_thread_id(cls, value: str | None) -> str | None:
        """Exige un UUID y lo normaliza; None queda para que la API genere uno."""
        if value is None:
            return None
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("thread_id debe ser un UUID") from exc

    @field_validator("sources")
    @classmethod
    def _clean_sources(cls, value: list[str] | None) -> list[str] | None:
        """Normaliza la selección: sin vacíos ni duplicados, acotada en cantidad y tamaño."""
        if value is None:
            return None
        cleaned: list[str] = []
        for raw in value:
            name = raw.strip()
            if not name:
                raise ValueError("los nombres de archivo no pueden estar vacíos")
            if len(name) > MAX_SOURCE_NAME_CHARS:
                raise ValueError(f"cada nombre admite hasta {MAX_SOURCE_NAME_CHARS} caracteres")
            if name not in cleaned:
                cleaned.append(name)
        if not cleaned:
            raise ValueError("sources no puede ser una lista vacía; omitilo para usar todos")
        if len(cleaned) > MAX_SOURCES:
            raise ValueError(f"sources admite hasta {MAX_SOURCES} archivos")
        return cleaned


class Usage(BaseModel):
    """Consumo de una corrida."""

    tokens: int = 0
    searches: int = 0
    tool_calls: int = 0
    cost_usd: float = 0.0


class ContextUsage(BaseModel):
    """Ocupación del contexto del agente que respondió en el último turno."""

    tokens: int = Field(description="Pico de tokens de entrada del agente en el turno.")
    summary_at: int = Field(description="Tokens a partir de los cuales se resume el historial.")
    window: int = Field(description="Ventana de contexto del modelo (0 si no se conoce).")
    model: str | None = None


class TurnResult(BaseModel):
    """Resultado persistido de un turno: lo que el cliente muestra como respuesta final."""

    answer: str
    document_id: str | None = None
    usage: Usage = Field(default_factory=Usage)
    truncated: bool = False
    # Modo fast: la respuesta no cita archivos ni URLs y no se buscó nada, aunque había
    # documentos adjuntos.
    unsourced: bool = False
    context: ContextUsage | None = None


class ChatResponse(TurnResult):
    """Respuesta de `POST /api/chat` con `stream=false`."""

    thread_id: str


class ThreadSummary(BaseModel):
    """Una conversación del índice: título (primera consulta) y última actividad."""

    thread_id: str
    title: str
    updated_at: datetime


class ThreadPage(BaseModel):
    """Página de conversaciones; `next_offset` es None en la última."""

    items: list[ThreadSummary]
    limit: int
    offset: int
    next_offset: int | None = None


class ThreadMessage(BaseModel):
    """Un mensaje de texto del historial (sin mensajes de tool)."""

    role: Literal["human", "ai"]
    content: str


class DocumentList(BaseModel):
    """Archivos indexados."""

    sources: list[str]


class UploadedFile(BaseModel):
    """Un archivo indexado y la cantidad de chunks que generó."""

    name: str
    chunks: int


class RejectedFile(BaseModel):
    """Un archivo rechazado y su motivo."""

    name: str
    reason: str


class UploadResult(BaseModel):
    """Resultado de un upload: todos los archivos procesados y los rechazados."""

    files: list[UploadedFile]
    rejected: list[RejectedFile]
