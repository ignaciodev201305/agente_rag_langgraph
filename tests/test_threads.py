"""Tests del índice de conversaciones."""

from app.threads import TITLE_MAX_CHARS, ThreadIndex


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
