from __future__ import annotations

import logging
from collections.abc import Callable

import pytest

from petlyuryk.pipeline import STOP, Pipeline, ReplyTo, Request, Response, Stop


def _answer(intent: str, calls: list[str]):
    async def handler(request: Request) -> Response:
        calls.append(intent)
        return Response(intent, f"відповідь {intent}", request.id)

    handler.__name__ = intent
    return handler


def _pass(label: str, calls: list[str]):
    async def handler(request: Request) -> None:
        calls.append(label)

    handler.__name__ = label
    return handler


async def test_empty_pipeline_returns_none(make_request: Callable[..., Request]) -> None:
    assert await Pipeline().process(make_request()) is None


async def test_first_response_wins_and_stops_chain(make_request: Callable[..., Request]) -> None:
    calls: list[str] = []
    p = Pipeline()
    p.add(_pass("a", calls))
    p.add(_answer("b", calls))
    p.add(_answer("c", calls))
    response = await p.process(make_request(id=7))
    assert response == Response("b", "відповідь b", 7)
    assert calls == ["a", "b"]


async def test_handlers_run_in_registration_order(make_request: Callable[..., Request]) -> None:
    calls: list[str] = []
    p = Pipeline()
    for label in ("one", "two", "three"):
        p.add(_pass(label, calls))
    assert await p.process(make_request()) is None
    assert calls == ["one", "two", "three"]
    assert p.names == ["one", "two", "three"]


async def test_stop_ends_chain_without_response(make_request: Callable[..., Request]) -> None:
    calls: list[str] = []

    async def stopper(request: Request) -> Stop:
        calls.append("stop")
        return STOP

    p = Pipeline()
    p.add(stopper)
    p.add(_answer("late", calls))
    assert await p.process(make_request()) is None
    assert calls == ["stop"]


async def test_failing_handler_is_skipped(
    make_request: Callable[..., Request], caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[str] = []

    async def broken(request: Request) -> None:
        raise RuntimeError("boom")

    p = Pipeline()
    p.add(broken, name="broken")
    p.add(_answer("ok", calls))
    with caplog.at_level(logging.ERROR):
        response = await p.process(make_request())
    assert response is not None and response.intent == "ok"
    assert any("broken" in m for m in caplog.messages)


def test_make_request_overrides(make_request: Callable[..., Request]) -> None:
    default = make_request()
    assert default.is_bot_trigger and not default.is_group and default.reply_to is None
    reply = ReplyTo(message_id=5, user_id=9, text="привіт", is_addressed_to_bot=True)
    custom = make_request(text="ы", is_group=True, reply_to=reply)
    assert custom.text == "ы" and custom.is_group and custom.reply_to == reply
    assert custom.chat_id == default.chat_id
