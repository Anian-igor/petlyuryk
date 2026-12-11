from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

from petlyuryk.features.stats import ERROR_TEXT, stats_answer
from petlyuryk.pipeline import Request
from petlyuryk.storage import Storage


@pytest.fixture
async def storage(tmp_path: Path) -> AsyncIterator[Storage]:
    async with Storage(tmp_path / "state" / "petlyuryk.db") as s:
        yield s


async def test_schema_and_wal(storage: Storage) -> None:
    assert await storage.schema_version() == 1
    async with storage.db.execute("PRAGMA journal_mode") as cur:
        assert (await cur.fetchone()) == ("wal",)
    assert await storage.ping()


async def test_counters(storage: Storage) -> None:
    assert await storage.get_chat(1) is None
    await storage.bump_processed(1, "Група")
    await storage.bump_processed(1)
    await storage.bump_responded(1)
    await storage.bump_piss(1)
    await storage.bump_piss(1)
    stats = await storage.get_chat(1)
    assert stats is not None
    assert (stats.title, stats.processed, stats.responded, stats.piss) == ("Група", 2, 1, 2)
    assert await storage.get_chat(2) is None


async def test_title_updates_but_none_keeps_old(storage: Storage) -> None:
    await storage.bump_processed(1, "Стара")
    await storage.bump_processed(1, "Нова")
    await storage.bump_processed(1, None)
    stats = await storage.get_chat(1)
    assert stats is not None and stats.title == "Нова"


async def test_100_parallel_increments(storage: Storage) -> None:
    await asyncio.gather(*(storage.bump_piss(7) for _ in range(100)))
    await asyncio.gather(*(storage.bump_processed(7) for _ in range(100)))
    stats = await storage.get_chat(7)
    assert stats is not None and stats.piss == 100 and stats.processed == 100


async def test_parallel_connections_do_not_lose_updates(tmp_path: Path) -> None:
    path = tmp_path / "shared.db"
    async with Storage(path) as a, Storage(path) as b:
        await asyncio.gather(*(s.bump_responded(3) for _ in range(50) for s in (a, b)))
        stats = await a.get_chat(3)
    assert stats is not None and stats.responded == 100


async def test_persists_and_migration_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "p.db"
    async with Storage(path) as s:
        await s.bump_piss(1)
    async with Storage(path) as s:
        assert await s.schema_version() == 1
        stats = await s.get_chat(1)
        assert stats is not None and stats.piss == 1


async def test_not_opened_raises(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        await Storage(tmp_path / "x.db").get_chat(1)


async def test_stats_text(storage: Storage, make_request: Callable[..., Request]) -> None:
    request = make_request(chat_id=5, chat_title="Хрінові вини")
    assert await stats_answer(request, storage) is None
    await storage.bump_processed(5, "Хрінові вини")
    await storage.bump_processed(5)
    await storage.bump_responded(5)
    await storage.bump_piss(5)
    assert await stats_answer(request, storage) == (
        "У чаті Хрінові вини було оброблено 2 повідомлень та надіслано 1 відповідей. "
        "Струменів відправлено: 1."
    )


async def test_stats_private_chat_uses_first_name(
    storage: Storage, make_request: Callable[..., Request]
) -> None:
    await storage.bump_processed(9)
    text = await stats_answer(make_request(chat_id=9, chat_title=None, first_name="Тарас"), storage)
    assert text is not None and text.startswith("У чаті Тарас було")


async def test_stats_error(tmp_path: Path, make_request: Callable[..., Request]) -> None:
    broken = Storage(tmp_path / "never-opened.db")
    assert await stats_answer(make_request(), broken) == ERROR_TEXT
