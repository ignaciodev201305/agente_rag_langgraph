"""Tests del índice de conversaciones."""

import asyncio

from persistence.threads import TITLE_MAX_CHARS, ThreadIndex


async def test_touch_creates_then_updates_without_changing_title(tmp_path):
    async with ThreadIndex.open(tmp_path / "t.sqlite") as index:
        assert not await index.exists("a")
        await index.touch("a", "  una   consulta\nlarga " + "x" * 200)
        await index.touch("b", "otra")
        first = await index.list(10)
        assert [t.thread_id for t in first] == ["b", "a"]
        assert first[1].title.startswith("una consulta larga")
        assert len(first[1].title) == TITLE_MAX_CHARS

        await index.touch("a", "segunda consulta")  # sube a la cima, conserva el título
        again = await index.list(10)
        assert [t.thread_id for t in again] == ["a", "b"]
        assert again[0].title == first[1].title
        assert await index.exists("a")
        assert [t.thread_id for t in await index.list(1, offset=1)] == ["b"]


async def test_daily_spend_accumulates_per_day(tmp_path):
    async with ThreadIndex.open(tmp_path / "t.sqlite") as index:
        assert await index.spent_today() == 0.0
        await index.add_spend(0.01)
        await index.add_spend(0.02)
        await index.add_spend(0)  # las corridas sin costo no escriben
        assert abs(await index.spent_today() - 0.03) < 1e-12


async def test_daily_budget_reservation_is_atomic_across_connections(tmp_path):
    path = tmp_path / "t.sqlite"
    async with ThreadIndex.open(path) as first, ThreadIndex.open(path) as second:
        await first.add_spend(0.25)
        reservations = await asyncio.gather(
            first.reserve_spend(0.50, 1.0),
            second.reserve_spend(0.50, 1.0),
        )
        accepted = [reservation for reservation in reservations if reservation is not None]
        assert len(accepted) == 1
        assert await second.spent_today() == 0.75

        await second.settle_spend(accepted[0], 0.125)
        assert await first.spent_today() == 0.375
        assert await first.reserve_spend(0.50, 1.0) is not None

    async with ThreadIndex.open(path) as reopened:
        assert await reopened.spent_today() == 0.875
        assert await reopened.reserve_spend(0.50, 1.0) is None
