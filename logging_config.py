"""Configuración del logging de la aplicación."""

import logging


def configure_logging(level: str = "INFO") -> None:
    """Configura el logging raíz con timestamp, nivel y nombre del logger."""
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
