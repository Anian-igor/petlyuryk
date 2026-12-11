"""SQLite-сховище (P18): лічильники по чатах — оброблені повідомлення, відповіді, «струмені».

Одне з'єднання aiosqlite на процес: запити до нього виконуються послідовно, а кожен інкремент —
атомарний ``INSERT … ON CONFLICT DO UPDATE SET x = x + 1``, тож паралельні корутини не гублять оновлень.
Схема версіонується через ``PRAGMA user_version`` — нові міграції додаються в ``_MIGRATIONS``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Literal, Self

import aiosqlite

_MIGRATIONS: list[str] = [
    # 1: початкова схема
    """
    CREATE TABLE IF NOT EXISTS chats (
        chat_id    INTEGER PRIMARY KEY,
        title      TEXT,
        processed  INTEGER NOT NULL DEFAULT 0,
        responded  INTEGER NOT NULL DEFAULT 0,
        piss       INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    );
    """,
]

Counter = Literal["processed", "responded", "piss"]


@dataclass(frozen=True, slots=True)
class ChatStats:
    chat_id: int
    title: str | None
    processed: int
    responded: int
    piss: int


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._db: aiosqlite.Connection | None = None

    async def open(self) -> None:
        if self._db is not None:
            return
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA busy_timeout=5000")
        await self._migrate()

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    async def __aenter__(self) -> Self:
        await self.open()
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self.close()

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Storage не відкрито: викличте open() або використайте async with")
        return self._db

    async def _migrate(self) -> None:
        async with self.db.execute("PRAGMA user_version") as cursor:
            row = await cursor.fetchone()
        version = int(row[0]) if row else 0
        for number, script in enumerate(_MIGRATIONS[version:], start=version + 1):
            await self.db.executescript(script)
            await self.db.execute(f"PRAGMA user_version = {number}")
        await self.db.commit()

    async def schema_version(self) -> int:
        async with self.db.execute("PRAGMA user_version") as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row else 0

    async def _bump(self, counter: Counter, chat_id: int, title: str | None) -> None:
        # counter — Literal, тож підстановка в SQL безпечна.
        await self.db.execute(
            f"""
            INSERT INTO chats (chat_id, title, {counter}, updated_at) VALUES (?, ?, 1, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                {counter} = {counter} + 1,
                title = COALESCE(excluded.title, chats.title),
                updated_at = excluded.updated_at
            """,
            (chat_id, title, _now()),
        )
        await self.db.commit()

    async def bump_processed(self, chat_id: int, title: str | None = None) -> None:
        await self._bump("processed", chat_id, title)

    async def bump_responded(self, chat_id: int, title: str | None = None) -> None:
        await self._bump("responded", chat_id, title)

    async def bump_piss(self, chat_id: int, title: str | None = None) -> None:
        await self._bump("piss", chat_id, title)

    async def get_chat(self, chat_id: int) -> ChatStats | None:
        async with self.db.execute(
            "SELECT chat_id, title, processed, responded, piss FROM chats WHERE chat_id = ?", (chat_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return ChatStats(*row) if row else None

    async def ping(self) -> bool:
        """Для healthcheck (P21)."""
        async with self.db.execute("SELECT 1") as cursor:
            return (await cursor.fetchone()) == (1,)
