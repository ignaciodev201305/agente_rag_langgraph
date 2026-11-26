"""Carga de system prompts desde archivos `.md`."""

from functools import cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent


@cache
def load_prompt(name: str) -> str:
    """Lee `harness/prompts/<name>.md` (cacheado)."""
    if Path(name).name != name:
        raise ValueError(f"Nombre de prompt inválido: {name}")
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()
