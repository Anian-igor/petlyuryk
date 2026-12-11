"""Реакція на російську мову (P15) — головна функція бота.

Якщо детектор каже ``RU``, бот відповідає reply'єм випадковим рядком із пулу ``russian``, навіть
коли до нього не зверталися. Щоб не спамити, одна людина в одному чаті отримує таку відповідь не
частіше ніж раз на ``cooldown_seconds``. Кулдаун стосується лише цієї реакції.

Російське повідомлення, на яке бот не відповів (кулдаун або не випала ймовірність), повертає
``STOP``: далі по конвеєру воно не йде, бо команди обробляються лише для української/невідомої мови.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from typing import Protocol

from petlyuryk.lang import Detection
from petlyuryk.logging import log_event
from petlyuryk.pipeline import STOP, Request, Response, Stop

logger = logging.getLogger(__name__)

INTENT = "russian"


class LanguageDetector(Protocol):
    def detect(self, text: str) -> Detection: ...


class RussianHandler:
    def __init__(
        self,
        detector: LanguageDetector,
        responses: list[str],
        *,
        cooldown_seconds: float = 120,
        reply_probability: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        random_fn: Callable[[], float] = random.random,
        choice_fn: Callable[[list[str]], str] = random.choice,
    ) -> None:
        if not responses:
            raise ValueError("порожній пул відповідей на російську")
        self._detector = detector
        self._responses = list(responses)
        self._cooldown = cooldown_seconds
        self._probability = reply_probability
        self._clock = clock
        self._random = random_fn
        self._choice = choice_fn
        self._last_reply: dict[tuple[int, int], float] = {}

    def _in_cooldown(self, key: tuple[int, int], now: float) -> bool:
        last = self._last_reply.get(key)
        return last is not None and now - last < self._cooldown

    def _prune(self, now: float) -> None:
        """Прибрати записи, чий кулдаун минув, щоб словник не ріс безкінечно."""
        if len(self._last_reply) < 1024:
            return
        expired = [k for k, t in self._last_reply.items() if now - t >= self._cooldown]
        for key in expired:
            del self._last_reply[key]

    async def __call__(self, request: Request) -> Response | Stop | None:
        detection = self._detector.detect(request.text)
        log_event(
            logger,
            logging.DEBUG,
            "lang",
            lang=detection.lang,
            confidence=round(detection.confidence, 2),
            reason=detection.reason,
        )
        if detection.lang != "RU":
            return None

        key = (request.chat_id, request.user_id)
        now = self._clock()
        if self._in_cooldown(key, now):
            log_event(logger, logging.INFO, "russian_cooldown", chat=request.chat_id, user=request.user_id)
            return STOP
        if self._probability < 1.0 and self._random() >= self._probability:
            return STOP

        self._prune(now)
        self._last_reply[key] = now
        log_event(logger, logging.INFO, "russian_reply", chat=request.chat_id, user=request.user_id)
        return Response(intent=INTENT, text=self._choice(self._responses), reply_to_message_id=request.id)
