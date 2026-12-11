"""P20: перетворення Message → Request, BotLogic і надсилання — без мережі Telegram."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage
from aiogram.types import (
    Chat,
    ChatMemberAdministrator,
    ChatMemberLeft,
    ChatMemberMember,
    ChatMemberUpdated,
    Message,
    MessageOriginUser,
    User,
)

from petlyuryk import bot as bot_module
from petlyuryk.bot import (
    BotIdentity,
    BotLogic,
    Outgoing,
    build_pipeline,
    is_bot_added,
    message_to_request,
    send_with_retry,
)
from petlyuryk.config import Settings
from petlyuryk.http import HttpClient
from petlyuryk.lang import Detector
from petlyuryk.resources import load_resources
from petlyuryk.storage import Storage

ME = BotIdentity(id=999, username="petlyuryk_bot")
BOT_USER = User(id=999, is_bot=True, first_name="Петлюрик", username="petlyuryk_bot")
ALICE = User(id=1, is_bot=False, first_name="Аліса", username="alice")
BOB = User(id=2, is_bot=False, first_name="Боб")
STARTED = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
NOW = STARTED + timedelta(minutes=5)
PRIVATE = Chat(id=1, type="private", first_name="Аліса")
GROUP = Chat(id=-100, type="supergroup", title="Хрінові вини")


def msg(
    text: str | None = "Привіт", *, chat: Chat = GROUP, user: User | None = ALICE, **extra: Any
) -> Message:
    fields: dict[str, Any] = {"message_id": 10, "date": NOW, "chat": chat, "from_user": user, "text": text}
    fields.update(extra)
    return Message(**fields)


# --- Message → Request ---------------------------------------------------------------------------


def test_private_message() -> None:
    req = message_to_request(msg("Як справи?", chat=PRIVATE), ME, STARTED)
    assert req is not None
    assert (req.is_group, req.is_bot_trigger, req.text, req.chat_id, req.user_id) == (
        False,
        False,
        "Як справи?",
        1,
        1,
    )
    assert req.first_name == "Аліса" and req.username == "alice" and req.reply_to is None


@pytest.mark.parametrize(
    ("text", "clean"),
    [
        ("Петлюрику, як там долар?", "як там долар?"),
        ("петлюрик курс", "курс"),
        ("@petlyuryk_bot анекдот", "анекдот"),
        ("/start@petlyuryk_bot", "/start"),
    ],
)
def test_group_with_trigger(text: str, clean: str) -> None:
    req = message_to_request(msg(text), ME, STARTED)
    assert req is not None and req.is_group and req.is_bot_trigger and req.text == clean
    assert req.chat_title == "Хрінові вини"


def test_group_without_trigger() -> None:
    req = message_to_request(msg("Що там у вас?"), ME, STARTED)
    assert req is not None and not req.is_bot_trigger and req.text == "Що там у вас?"


def test_reply_to_bot() -> None:
    original = msg("Поясни.", user=BOT_USER, message_id=5)
    req = message_to_request(msg("та ні", reply_to_message=original), ME, STARTED)
    assert req is not None and req.reply_to is not None
    assert (req.reply_to.message_id, req.reply_to.user_id, req.reply_to.text) == (5, 999, "Поясни.")
    assert req.reply_to.is_addressed_to_bot


def test_reply_to_other_user_with_caption() -> None:
    original = msg(None, user=BOB, message_id=6, caption="фото дня")
    req = message_to_request(msg("тут база", reply_to_message=original), ME, STARTED)
    assert req is not None and req.reply_to is not None
    assert (req.reply_to.user_id, req.reply_to.text, req.reply_to.is_addressed_to_bot) == (
        2,
        "фото дня",
        False,
    )


def test_topic_root_is_not_reply() -> None:
    root = msg(None, user=BOB, message_id=77, forum_topic_created={"name": "Флуд", "icon_color": 1})
    req = message_to_request(
        msg("привіт", reply_to_message=root, is_topic_message=True, message_thread_id=77), ME, STARTED
    )
    assert req is not None and req.reply_to is None


@pytest.mark.parametrize(
    "message",
    [
        pytest.param(
            msg("Переслане", forward_origin=MessageOriginUser(date=NOW, sender_user=BOB)), id="forwarded"
        ),
        pytest.param(msg("Привіт", user=BOT_USER), id="from-bot"),
        pytest.param(msg("Привіт", user=None), id="no-sender"),
        pytest.param(msg(None, caption="тільки фото"), id="no-text"),
        pytest.param(msg("Старе", date=STARTED - timedelta(seconds=1)), id="before-start"),
        pytest.param(msg("Канал", is_automatic_forward=True), id="automatic-forward"),
    ],
)
def test_filtered(message: Message) -> None:
    assert message_to_request(message, ME, STARTED) is None


# --- BotLogic -----------------------------------------------------------------------------------


@pytest.fixture
async def logic(tmp_path: Path) -> AsyncIterator[BotLogic]:
    settings = Settings(telegram_token="t")  # type: ignore[arg-type]
    resources = load_resources()
    http = HttpClient(timeout=0.3)
    async with Storage(tmp_path / "db.sqlite") as storage:
        pipeline = build_pipeline(
            settings=settings, storage=storage, http=http, detector=Detector(), resources=resources
        )
        yield BotLogic(
            me=ME,
            pipeline=pipeline,
            storage=storage,
            welcome=resources.pools["welcome"],
            started_at=STARTED,
            choice_fn=lambda items: items[0],
        )
    await http.aclose()


async def test_start_in_private_and_group(logic: BotLogic) -> None:
    welcome = load_resources().pools["welcome"][0]
    assert await logic.on_message(msg("/start", chat=PRIVATE)) == Outgoing(1, welcome)
    assert await logic.on_message(msg("/start@petlyuryk_bot")) == Outgoing(-100, welcome)
    out = await logic.on_message(msg("/start"))
    assert out is None or out.text != welcome


async def test_russian_in_group_gets_reply_and_counts(logic: BotLogic) -> None:
    out = await logic.on_message(msg("Что ты вообще несёшь, я не понимаю"))
    assert out is not None and out.reply_to_message_id == 10
    assert out.text in load_resources().pools["russian"]
    await logic.delivered(out)
    stats = await logic.storage.get_chat(-100)
    assert stats is not None and (stats.processed, stats.responded) == (1, 1)


async def test_ukrainian_in_group_is_silent_but_counted(logic: BotLogic) -> None:
    assert await logic.on_message(msg("Добрий вечір, як ваші справи?")) is None
    stats = await logic.storage.get_chat(-100)
    assert stats is not None and (stats.processed, stats.responded) == (1, 0)


async def test_rules_and_commands(logic: BotLogic) -> None:
    out = await logic.on_message(msg("Слава Україні!"))
    assert out is not None and out.text == "Героям Слава!"
    out = await logic.on_message(msg("Петлюрику, чий Крим?"))
    assert out is not None and out.text == "Крим - це Україна."


async def test_topic_reply_keeps_thread(logic: BotLogic) -> None:
    out = await logic.on_message(msg("Слава Україні!", is_topic_message=True, message_thread_id=77))
    assert out is not None and out.message_thread_id == 77


def member_update(old: Any, new: Any, chat: Chat = GROUP) -> ChatMemberUpdated:
    return ChatMemberUpdated(chat=chat, from_user=ALICE, date=NOW, old_chat_member=old, new_chat_member=new)


def test_bot_added_detection(logic: BotLogic) -> None:
    left = ChatMemberLeft(user=BOT_USER)
    member = ChatMemberMember(user=BOT_USER)
    # поля прав адміністратора змінюються з версіями Bot API — для тесту важливий лише статус
    admin = ChatMemberAdministrator.model_construct(user=BOT_USER, status="administrator")
    assert is_bot_added(member_update(left, member))
    assert not is_bot_added(member_update(member, admin))
    assert not is_bot_added(member_update(member, left))
    assert not is_bot_added(member_update(left, member, chat=PRIVATE))
    out = logic.on_my_chat_member(member_update(left, member))
    assert out == Outgoing(-100, load_resources().pools["welcome"][0])
    assert logic.on_my_chat_member(member_update(member, left)) is None


# --- надсилання ---------------------------------------------------------------------------------


async def test_send_retries_once_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(bot_module.asyncio, "sleep", fake_sleep)
    calls: list[Outgoing] = []

    async def send(outgoing: Outgoing) -> None:
        calls.append(outgoing)
        if len(calls) == 1:
            raise TelegramRetryAfter(SendMessage(chat_id=1, text="x"), "Too Many Requests", retry_after=3)

    assert await send_with_retry(send, Outgoing(1, "x"))
    assert len(calls) == 2 and sleeps == [3]


async def test_send_gives_up_after_second_429(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(bot_module.asyncio, "sleep", fake_sleep)

    async def send(outgoing: Outgoing) -> None:
        raise TelegramRetryAfter(SendMessage(chat_id=1, text="x"), "Too Many Requests", retry_after=1)

    assert not await send_with_retry(send, Outgoing(1, "x"))


async def test_send_forbidden_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    async def send(outgoing: Outgoing) -> None:
        raise TelegramForbiddenError(SendMessage(chat_id=1, text="x"), "bot was kicked")

    assert not await send_with_retry(send, Outgoing(1, "x"))
    assert any("send_failed" in m and "TelegramForbiddenError" in m for m in caplog.messages)
