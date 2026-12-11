"""Команда «стата» (P18): лічильники чату з SQLite. Текст — дослівно як у legacy/module-ua-core.ts."""

from __future__ import annotations

import logging

from petlyuryk.pipeline import Request
from petlyuryk.storage import ChatStats, Storage

logger = logging.getLogger(__name__)

ERROR_TEXT = "Щось пішло не так. Голова тлумачиться..."


def format_stats(stats: ChatStats, chat_name: str) -> str:
    return (
        f"У чаті {chat_name} було оброблено {stats.processed} повідомлень "
        f"та надіслано {stats.responded} відповідей. Струменів відправлено: {stats.piss}."
    )


def chat_name(request: Request, stats: ChatStats | None = None) -> str:
    """Назва як у legacy: назва чату, інакше ім'я, інакше username."""
    return (
        (stats.title if stats else None) or request.chat_title or request.first_name or request.username or ""
    )


async def stats_answer(request: Request, storage: Storage) -> str | None:
    """Текст відповіді на «стата». ``None`` — чату ще немає в БД (як у legacy: мовчати)."""
    try:
        stats = await storage.get_chat(request.chat_id)
    except Exception:
        logger.exception("stats failed")
        return ERROR_TEXT
    if stats is None:
        return None
    return format_stats(stats, chat_name(request, stats))
