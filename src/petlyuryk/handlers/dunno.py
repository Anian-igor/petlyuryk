"""Ланцюг «не знаю» (P17c, правило 5.1 п. 8) — дослівно з None-інтенту legacy/module-ua-core.ts.

Спрацьовує останнім у конвеєрі, коли жоден інтент не підійшов, і лише у відповідь на повідомлення бота:

* бот писав рядок із ``dunno_end`` → ``...``;
* бот писав рядок із ``dunno_ask`` → випадковий рядок із ``dunno_end``;
* будь-що інше від бота (крім ``...``) → випадковий рядок із ``dunno_ask``.

Без reply на бота — мовчати.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from petlyuryk.pipeline import Request, Response
from petlyuryk.resources import Resources, load_resources

ELLIPSIS = "..."


class DunnoHandler:
    def __init__(
        self,
        resources: Resources | None = None,
        choice_fn: Callable[[list[str]], str] = random.choice,
    ) -> None:
        res = resources or load_resources()
        self._ask = list(res.pools["dunno_ask"])
        self._end = list(res.pools["dunno_end"])
        self._choice = choice_fn

    def answer(self, bot_text: str) -> str | None:
        if bot_text == ELLIPSIS:
            return None
        if bot_text in self._end:
            return ELLIPSIS
        if bot_text in self._ask:
            return self._choice(self._end)
        return self._choice(self._ask)

    async def __call__(self, request: Request) -> Response | None:
        reply = request.reply_to
        if reply is None or not reply.is_addressed_to_bot:
            return None
        text = self.answer(reply.text)
        if text is None:
            return None
        return Response(intent="dunno", text=text, reply_to_message_id=request.id)
