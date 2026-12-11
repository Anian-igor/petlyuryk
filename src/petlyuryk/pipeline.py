"""Конвеєр обробки повідомлень (аналог legacy/src/controller.ts).

Кожен хендлер — асинхронна функція ``(Request) -> Response | Stop | None``:

* ``Response`` — відповідь знайдено, конвеєр зупиняється;
* ``STOP`` — відповіді немає, але далі повідомлення обробляти не треба (напр., спрацював cooldown);
* ``None`` — хендлер не впізнав повідомлення, іде наступний.

Хендлер, що кинув виняток, не валить конвеєр: помилка логується, обробка йде далі.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from petlyuryk.logging import log_event

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ReplyTo:
    """Повідомлення, на яке відповів користувач."""

    message_id: int
    user_id: int
    text: str
    is_addressed_to_bot: bool


@dataclass(frozen=True, slots=True)
class Request:
    id: int
    chat_id: int
    chat_title: str | None
    is_group: bool
    user_id: int
    username: str | None
    first_name: str | None
    text: str
    is_bot_trigger: bool
    reply_to: ReplyTo | None = None


@dataclass(frozen=True, slots=True)
class Response:
    intent: str
    text: str
    reply_to_message_id: int | None = None


class Stop:
    """Сигнал «відповіді немає, далі не обробляти». Єдиний екземпляр — ``STOP``."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "STOP"


STOP = Stop()

Handler = Callable[[Request], Awaitable["Response | Stop | None"]]


class Pipeline:
    def __init__(self) -> None:
        self._handlers: list[tuple[str, Handler]] = []

    @property
    def names(self) -> list[str]:
        """Назви хендлерів у порядку виконання."""
        return [name for name, _ in self._handlers]

    def add(self, handler: Handler, name: str | None = None) -> None:
        """Додати хендлер в кінець конвеєра."""
        label = name or str(getattr(handler, "__name__", repr(handler)))
        self._handlers.append((label, handler))

    async def process(self, request: Request) -> Response | None:
        """Прогнати запит через хендлери; повернути першу відповідь або ``None``."""
        for name, handler in self._handlers:
            try:
                result = await handler(request)
            except Exception:
                logger.exception("handler failed: %s", name)
                continue
            if isinstance(result, Response):
                log_event(logger, logging.DEBUG, "handled", handler=name, intent=result.intent)
                return result
            if isinstance(result, Stop):
                log_event(logger, logging.DEBUG, "stopped", handler=name)
                return None
        return None
