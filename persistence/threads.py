"""Índice de conversaciones (thread_id, título, fechas) y gasto diario, sobre aiosqlite."""

import sqlite3
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from schemas import ThreadSummary

TITLE_MAX_CHARS = 80

_SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
    thread_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

# Gasto estimado por día (UTC) de las corridas exitosas, para el tope DAILY_MAX_USD.
_SPEND_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_spend (
    day TEXT PRIMARY KEY,
    cost_usd REAL NOT NULL
)
"""


_TURN_SPEND_SCHEMA = """
CREATE TABLE IF NOT EXISTS turn_spend (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    cost_usd REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS turn_spend_day ON turn_spend(day);
"""

_DAY_TOTAL = """
    COALESCE((SELECT cost_usd FROM daily_spend WHERE day = :day), 0)
    + COALESCE((SELECT SUM(cost_usd) FROM turn_spend WHERE day = :day), 0)
"""


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


class ThreadIndex:
    """Lista las conversaciones para el historial; el contenido vive en el checkpointer.

    Usa su propio archivo SQLite (no el de los checkpoints) para no competir por el lock de
    escritura con el checkpointer durante las corridas.
    """

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    @classmethod
    @asynccontextmanager
    async def open(cls, path: Path) -> AsyncIterator["ThreadIndex"]:
        """Abre la base (creando la tabla) y la cierra al salir."""
        async with aiosqlite.connect(path, isolation_level=None) as conn:
            await conn.execute(_SCHEMA)
            await conn.execute(_SPEND_SCHEMA)
            await conn.executescript(_TURN_SPEND_SCHEMA)
            yield cls(conn)

    async def touch(self, thread_id: str, first_query: str) -> None:
        """Crea el thread con la primera consulta como título, o actualiza `updated_at`."""
        title = " ".join(first_query.split())[:TITLE_MAX_CHARS]
        now = datetime.now(UTC).isoformat()
        await self._conn.execute(
            "INSERT INTO threads (thread_id, title, created_at, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(thread_id) DO UPDATE SET updated_at = excluded.updated_at",
            (thread_id, title, now, now),
        )

    async def list(self, limit: int, offset: int = 0) -> list[ThreadSummary]:
        """Devuelve los threads por `updated_at` descendente."""
        self._conn.row_factory = sqlite3.Row
        async with self._conn.execute(
            "SELECT thread_id, title, updated_at FROM threads "
            "ORDER BY updated_at DESC, rowid DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
        return [ThreadSummary(**dict(row)) for row in rows]

    async def add_spend(self, cost_usd: float) -> None:
        """Suma el costo de una corrida al gasto del día (UTC)."""
        if cost_usd <= 0:
            return
        await self._conn.execute(
            "INSERT INTO daily_spend (day, cost_usd) VALUES (?, ?) "
            "ON CONFLICT(day) DO UPDATE SET cost_usd = cost_usd + excluded.cost_usd",
            (_today(), cost_usd),
        )

    async def reserve_spend(self, amount: float, limit: float) -> str | None:
        """Comprueba y reserva el costo en una sola escritura, también entre conexiones."""
        reservation_id = str(uuid.uuid4())
        params = {"id": reservation_id, "day": _today(), "amount": amount, "limit": limit}
        async with self._conn.execute(
            f"""
            INSERT INTO turn_spend (id, day, cost_usd)
            SELECT :id, :day, :amount
            WHERE ({_DAY_TOTAL}) < :limit
              AND ({_DAY_TOTAL}) + :amount <= :limit + 1e-12
            """,
            params,
        ) as cursor:
            return reservation_id if cursor.rowcount == 1 else None

    async def settle_spend(self, reservation_id: str, cost_usd: float) -> None:
        """Reemplaza el costo reservado por el medido en el día de admisión."""
        await self._conn.execute(
            "UPDATE turn_spend SET cost_usd = ? WHERE id = ?", (cost_usd, reservation_id)
        )

    async def spent_today(self) -> float:
        """Gasto estimado y reservas del día (UTC)."""
        async with self._conn.execute(f"SELECT {_DAY_TOTAL}", {"day": _today()}) as cursor:
            row = await cursor.fetchone()
        return float(row[0])

    async def exists(self, thread_id: str) -> bool:
        """Indica si el thread está en el índice."""
        async with self._conn.execute(
            "SELECT 1 FROM threads WHERE thread_id = ?", (thread_id,)
        ) as cursor:
            return await cursor.fetchone() is not None
