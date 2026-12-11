from __future__ import annotations

from collections.abc import Callable

import pytest

from petlyuryk.handlers.russian import RussianHandler
from petlyuryk.lang import Detection, Detector
from petlyuryk.pipeline import STOP, Pipeline, Request, Response
from petlyuryk.resources import load_resources


class FakeDetector:
    """Повертає RU для текстів, що починаються з «ru:», інакше UK."""

    def detect(self, text: str) -> Detection:
        if text.startswith("ru:"):
            return Detection(
                lang="RU", confidence=1.0, ru_tokens=0, uk_tokens=0, neutral_tokens=0, reason="fake"
            )
        return Detection(lang="UK", confidence=1.0, ru_tokens=0, uk_tokens=0, neutral_tokens=0, reason="fake")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def handler(clock: Clock) -> RussianHandler:
    return RussianHandler(FakeDetector(), ["Відповідь"], cooldown_seconds=120, clock=clock)


async def test_ru_gets_reply(handler: RussianHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(id=9, text="ru: привет"))
    assert response == Response("russian", "Відповідь", 9)


async def test_uk_is_ignored(handler: RussianHandler, make_request: Callable[..., Request]) -> None:
    assert await handler(make_request(text="привіт")) is None


async def test_cooldown_scenario(
    handler: RussianHandler, clock: Clock, make_request: Callable[..., Request]
) -> None:
    alice = {"chat_id": 1, "user_id": 10}
    assert isinstance(await handler(make_request(text="ru: раз", **alice)), Response)

    clock.now += 30
    assert await handler(make_request(text="ru: два", **alice)) is STOP

    bob = {"chat_id": 1, "user_id": 20}
    assert isinstance(await handler(make_request(text="ru: я Боб", **bob)), Response)

    clock.now += 91  # 121 с від першої відповіді Аліси
    assert isinstance(await handler(make_request(text="ru: три", **alice)), Response)


async def test_cooldown_is_per_chat(
    handler: RussianHandler, clock: Clock, make_request: Callable[..., Request]
) -> None:
    assert isinstance(await handler(make_request(text="ru: а", chat_id=1, user_id=10)), Response)
    assert isinstance(await handler(make_request(text="ru: б", chat_id=2, user_id=10)), Response)


async def test_cooldown_message_does_not_extend_cooldown(
    handler: RussianHandler, clock: Clock, make_request: Callable[..., Request]
) -> None:
    await handler(make_request(text="ru: раз"))
    clock.now += 100
    assert await handler(make_request(text="ru: два")) is STOP
    clock.now += 21  # 121 с від відповіді, 21 с від проігнорованого
    assert isinstance(await handler(make_request(text="ru: три")), Response)


async def test_uk_during_cooldown_passes_through(
    handler: RussianHandler, make_request: Callable[..., Request]
) -> None:
    await handler(make_request(text="ru: раз"))
    assert await handler(make_request(text="а тепер українською")) is None


@pytest.mark.parametrize(("roll", "replied"), [(0.2, True), (0.8, False)])
async def test_reply_probability(
    roll: float, replied: bool, clock: Clock, make_request: Callable[..., Request]
) -> None:
    h = RussianHandler(FakeDetector(), ["x"], reply_probability=0.5, clock=clock, random_fn=lambda: roll)
    result = await h(make_request(text="ru: привет"))
    assert isinstance(result, Response) is replied
    if not replied:
        assert result is STOP
        # не відповіли — кулдаун не почався
        h._random = lambda: 0.0
        assert isinstance(await h(make_request(text="ru: ещё")), Response)


async def test_stop_blocks_later_handlers(
    handler: RussianHandler, make_request: Callable[..., Request]
) -> None:
    calls: list[str] = []

    async def commands(request: Request) -> Response:
        calls.append(request.text)
        return Response("command", "ok")

    p = Pipeline()
    p.add(handler)
    p.add(commands)
    assert (await p.process(make_request(text="ru: раз"))).intent == "russian"  # type: ignore[union-attr]
    assert await p.process(make_request(text="ru: два")) is None
    assert (await p.process(make_request(text="українською"))).intent == "command"  # type: ignore[union-attr]
    assert calls == ["українською"]


def test_empty_pool_rejected() -> None:
    with pytest.raises(ValueError):
        RussianHandler(FakeDetector(), [])


async def test_with_real_detector_and_pool(make_request: Callable[..., Request]) -> None:
    pool = load_resources().pools["russian"]
    h = RussianHandler(Detector(), pool)
    response = await h(make_request(text="Что ты вообще несёшь?"))
    assert isinstance(response, Response) and response.text in pool
    assert await h(make_request(text="Що ти взагалі несеш?", user_id=999)) is None
