"""P17c: виконання інтентів (статичні відповіді, похвала/образи, реакції, вбудовані функції) і «не знаю»."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
import respx

from petlyuryk.features.warship import WARSHIP_URL
from petlyuryk.handlers.dunno import ELLIPSIS, DunnoHandler
from petlyuryk.handlers.intents import LOW_SCORE_ANSWER, IntentsHandler
from petlyuryk.http import API_ERROR_TEXT, HttpClient
from petlyuryk.pipeline import ReplyTo, Request
from petlyuryk.resources import load_resources
from petlyuryk.storage import Storage

RES = load_resources()
POOLS = RES.pools
first: Callable[[list[str]], str] = lambda items: items[0]  # noqa: E731


@pytest.fixture
async def storage(tmp_path: Path) -> AsyncIterator[Storage]:
    async with Storage(tmp_path / "db.sqlite") as s:
        yield s


@pytest.fixture
async def handler(storage: Storage) -> AsyncIterator[IntentsHandler]:
    http = HttpClient(timeout=0.3)
    yield IntentsHandler(
        storage=storage,
        http=http,
        alerts_url="https://alerts.test/s.json",
        choice_fn=first,
        random_fn=lambda: 0.5,
    )
    await http.aclose()


def reply(message_id: int = 50, *, to_bot: bool, text: str = "щось", user_id: int = 7) -> ReplyTo:
    return ReplyTo(message_id=message_id, user_id=user_id, text=text, is_addressed_to_bot=to_bot)


# --- адресація ----------------------------------------------------------------------------------


async def test_group_without_address_is_ignored(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    assert await handler(make_request(text="анекдот", is_group=True, is_bot_trigger=False)) is None


async def test_unknown_text_returns_none(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    assert await handler(make_request(text="що думаєш про погоду")) is None


async def test_common_phrase_is_not_command(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    assert await handler(make_request(text="гімно")) is None
    assert await handler(make_request(text="все")) is None


# --- статичні відповіді -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "intent", "answer"),
    [
        ("Петлюрику, привіт", "intent.chatter.hello", "Привіт."),
        ("чий Крим?", "intent.chatter.crimea", "Крим - це Україна."),
        ("я тебе кохаю", "intent.love.you", "&#60;3"),
        ("хочу канапку", "intent.alert.sandwich", "урааааа канапки"),
        ("анекдот", "intent.chatter.anecdote", POOLS["anecdote"][0]),
        ("заспівай гімн", "intent.chatter.hymn", "\n".join(POOLS["hymn"]).strip()),
    ],
)
async def test_static(
    handler: IntentsHandler, make_request: Callable[..., Request], text: str, intent: str, answer: str
) -> None:
    response = await handler(make_request(id=3, text=text))
    assert response is not None
    assert (response.intent, response.text, response.reply_to_message_id) == (intent, answer, 3)


# --- похвала/образи: точний vs нечіткий ---------------------------------------------------------


async def test_insult_exact_uses_pools(handler: IntentsHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(text="Петлюрику, ти лох"))
    assert response is not None and response.intent == "intent.insult"
    assert response.text in POOLS["hostile_generic"] + POOLS["hostile_piss"]


async def test_praise_exact(handler: IntentsHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(text="ти молодець"))
    assert response is not None and response.text == "Це так мило."


async def test_thanks_fuzzy_is_bykanuv(handler: IntentsHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(text="Дякую за поміч"))
    assert response is not None and response.intent == "intent.chatter.thanks"
    assert response.text == LOW_SCORE_ANSWER


# --- upvote ---------------------------------------------------------------------------------------


async def test_upvote_reply_praises_author(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    response = await handler(make_request(id=9, text="тут база", reply_to=reply(50, to_bot=False)))
    assert response is not None and response.intent == "intent.reaction.upvote"
    assert response.text == POOLS["friendly"][0] and response.reply_to_message_id == 50


async def test_upvote_without_reply_is_nice_try(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    response = await handler(make_request(id=9, text="тут база"))
    assert response is not None and response.reply_to_message_id == 9
    assert response.text == f"{POOLS['nice_try_upvote'][0]} {POOLS['hostile_piss'][0]}"


# --- downvote + лічильник ------------------------------------------------------------------------


async def piss_count(storage: Storage, chat_id: int = 100) -> int:
    stats = await storage.get_chat(chat_id)
    return stats.piss if stats else 0


async def test_downvote_reply_to_user(
    handler: IntentsHandler, storage: Storage, make_request: Callable[..., Request]
) -> None:
    response = await handler(make_request(id=9, text="струмінь", reply_to=reply(50, to_bot=False)))
    assert response is not None and response.intent == "intent.reaction.downvote"
    assert response.text == POOLS["hostile_piss"][0] and response.reply_to_message_id == 50
    assert await piss_count(storage) == 1


async def test_downvote_reply_to_bot_is_nice_try(
    handler: IntentsHandler, storage: Storage, make_request: Callable[..., Request]
) -> None:
    response = await handler(make_request(id=9, text="струмінь", reply_to=reply(50, to_bot=True)))
    assert response is not None and response.reply_to_message_id == 9
    assert response.text == f"{POOLS['nice_try_downvote'][0]} {POOLS['hostile_piss'][0]}"
    assert await piss_count(storage) == 1


async def test_downvote_without_reply(
    handler: IntentsHandler, storage: Storage, make_request: Callable[..., Request]
) -> None:
    response = await handler(make_request(id=9, text="Петлюрику, струмінь!"))
    assert response is not None and response.reply_to_message_id == 9
    assert response.text == POOLS["hostile_piss"][0]
    await handler(make_request(id=10, text="тут лох"))
    assert await piss_count(storage) == 2


# --- вбудовані функції -----------------------------------------------------------------------------


async def test_stats(handler: IntentsHandler, storage: Storage, make_request: Callable[..., Request]) -> None:
    await storage.bump_processed(100, "Чат")
    response = await handler(make_request(text="стата"))
    assert response is not None and response.text.startswith("У чаті Чат було оброблено 1 повідомлень")


async def test_stats_unknown_chat_is_silent(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    assert await handler(make_request(text="стата")) is None


@pytest.mark.parametrize(("roll", "answer"), [(0.5, "Ти - Тарас."), (0.1, "Ти - лох.")])
async def test_who_me(
    storage: Storage, make_request: Callable[..., Request], roll: float, answer: str
) -> None:
    h = IntentsHandler(storage=storage, http=HttpClient(), alerts_url="x", random_fn=lambda: roll)
    response = await h(make_request(text="хто я?", first_name="Тарас"))
    assert response is not None and response.text == answer


async def test_age(handler: IntentsHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(text="вік", reply_to=reply(to_bot=True)))
    assert response is not None and response.text.endswith("22.05.1879.")


async def test_market_currency_entity(handler: IntentsHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(text="як там рубль?"))
    assert response is not None and response.text == "Стабільно йде на дно."


async def test_api_failure_answers_error(
    handler: IntentsHandler, make_request: Callable[..., Request]
) -> None:
    with respx.mock:
        respx.get(WARSHIP_URL).respond(500)
        response = await handler(make_request(text="шо по русні?"))
    assert response is not None and response.text == API_ERROR_TEXT


# --- «не знаю» ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bot_text", "expected"),
    [
        (POOLS["dunno_end"][1], ELLIPSIS),
        (POOLS["dunno_ask"][2], POOLS["dunno_end"][0]),
        ("Привіт.", POOLS["dunno_ask"][0]),
        (ELLIPSIS, None),
    ],
)
async def test_dunno_chain(make_request: Callable[..., Request], bot_text: str, expected: str | None) -> None:
    h = DunnoHandler(choice_fn=first)
    response = await h(make_request(id=4, text="гмм", reply_to=reply(to_bot=True, text=bot_text)))
    if expected is None:
        assert response is None
    else:
        assert response is not None and response.text == expected and response.reply_to_message_id == 4


async def test_dunno_needs_reply_to_bot(make_request: Callable[..., Request]) -> None:
    h = DunnoHandler(choice_fn=first)
    assert await h(make_request(text="гмм")) is None
    assert await h(make_request(text="гмм", reply_to=reply(to_bot=False, text="Привіт."))) is None


async def test_alert_for_region(handler: IntentsHandler, make_request: Callable[..., Request]) -> None:
    payload = {
        "states": {"м. Київ": {"enabled": True, "districts": {}}, "Львівська область": {"enabled": False}}
    }
    with respx.mock:
        respx.get("https://alerts.test/s.json").respond(json=payload)
        kyiv = await handler(make_request(text="Петлюрику, тривога Київ"))
        lviv = await handler(make_request(text="Петлюрику, чи є тривога у Львові?"))
        everything = await handler(make_request(text="Петлюрику, де тривога?"))
    assert kyiv is not None and (kyiv.intent, kyiv.text) == ("intent.alert.all", "🔴 Київ — тривога!")
    assert lviv is not None and lviv.text == "🟢 Львівська область — тривоги немає."
    assert everything is not None and everything.text.endswith("м. Київ")


# --- команди без звертання -----------------------------------------------------------------------

WARSHIP_PAYLOAD = {"data": {"date": "2026-12-11", "stats": {"tanks": 1}, "increase": {"tanks": 0}}}
ALERTS_PAYLOAD = {"states": {"м. Київ": {"enabled": True, "districts": {}}}}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def unaddressed(storage: Storage) -> AsyncIterator[tuple[IntentsHandler, Clock]]:
    http = HttpClient(timeout=0.3)
    clock = Clock()
    yield (
        IntentsHandler(
            storage=storage,
            http=http,
            alerts_url="https://alerts.test/s.json",
            choice_fn=first,
            unaddressed_cooldown=60,
            clock=clock,
        ),
        clock,
    )
    await http.aclose()


def group(make_request: Callable[..., Request], text: str, **extra: object) -> Request:
    return make_request(text=text, is_group=True, is_bot_trigger=False, **extra)


async def test_unaddressed_commands_in_group(
    unaddressed: tuple[IntentsHandler, Clock], make_request: Callable[..., Request]
) -> None:
    handler, _ = unaddressed
    with respx.mock:
        respx.get(WARSHIP_URL).respond(json=WARSHIP_PAYLOAD)
        respx.get("https://alerts.test/s.json").respond(json=ALERTS_PAYLOAD)
        warship = await handler(group(make_request, "русня"))
        kyiv = await handler(group(make_request, "тривога Київ"))
        rate = await handler(group(make_request, "Рівень тривоги?"))
    assert warship is not None and warship.intent == "intent.warship"
    assert kyiv is not None and kyiv.text == "🔴 Київ — тривога!"
    assert rate is not None and rate.intent == "intent.alert.rate"


@pytest.mark.parametrize(
    "text",
    [
        "ця русня знову обстріляла Харків сьогодні вночі",  # довге повідомлення
        "русня знову обстріляла",  # непевний збіг
        "анекдот",  # не в списку
        "ти лох",  # не в списку
        "стата",  # не в списку за замовчуванням
    ],
)
async def test_unaddressed_ignores_chatter(
    unaddressed: tuple[IntentsHandler, Clock], make_request: Callable[..., Request], text: str
) -> None:
    handler, _ = unaddressed
    assert await handler(group(make_request, text)) is None


async def test_unaddressed_cooldown_per_chat_and_command(
    unaddressed: tuple[IntentsHandler, Clock], make_request: Callable[..., Request]
) -> None:
    handler, clock = unaddressed
    with respx.mock:
        respx.get(WARSHIP_URL).respond(json=WARSHIP_PAYLOAD)
        assert await handler(group(make_request, "русня")) is not None
        clock.now += 30
        assert await handler(group(make_request, "русня")) is None
        assert await handler(group(make_request, "русня", chat_id=555)) is not None  # інший чат
        assert (
            await handler(make_request(text="Петлюрику, русня", is_group=True)) is not None
        )  # зі звертанням
        clock.now += 31
        assert await handler(group(make_request, "русня")) is not None


async def test_unaddressed_disabled(storage: Storage, make_request: Callable[..., Request]) -> None:
    h = IntentsHandler(storage=storage, http=HttpClient(), alerts_url="x", unaddressed_intents=())
    assert await h(group(make_request, "як там рубль?")) is None
    assert await h(make_request(text="як там рубль?", is_group=True)) is not None


def test_unknown_unaddressed_intent_rejected(storage: Storage) -> None:
    with pytest.raises(ValueError):
        IntentsHandler(storage=storage, http=HttpClient(), alerts_url="x", unaddressed_intents=["nope"])
