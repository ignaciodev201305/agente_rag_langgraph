from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

# Tipos propios que el checkpoint puede deserializar (el DocumentModel vive en el estado).
CHECKPOINT_ALLOWED_TYPES = [
    ("schemas", "DocumentModel"),
    ("schemas", "Section"),
    ("schemas", "Paragraph"),
    ("app.schemas", "DocumentModel"),
    ("app.schemas", "Section"),
    ("app.schemas", "Paragraph"),
]


def checkpoint_serde() -> JsonPlusSerializer:
    """Serializador con allowlist explícita de msgpack.

    `saver.with_allowlist()` no hace nada en el modo por defecto de langgraph (que permite
    todo con un warning), así que la lista se pasa al construir el saver.
    """
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_ALLOWED_TYPES)
