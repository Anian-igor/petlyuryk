"""Telegram-бот на aiogram (P20): перетворення оновлень у ``Request``, конвеєр, надсилання відповідей.

Порядок обробки (розділ 5.1 плану): фільтр → звертання → ``/start`` → правила → детектор мови /
російська реакція → команди → «не знаю». Логіка, яка не потребує Telegram, винесена в чисті функції
(``message_to_request``, ``is_bot_added``) і клас ``BotLogic`` — їх тестують без мережі.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import regex
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter, TelegramUnauthorizedError
from aiogram.types import ChatMemberUpdated, LinkPreviewOptions, Message, ReplyParameters

from petlyuryk.config import Settings
from petlyuryk.handlers.dunno import DunnoHandler
from petlyuryk.handlers.intents import IntentsHandler
from petlyuryk.handlers.rules import RulesHandler
from petlyuryk.handlers.russian import LanguageDetector, RussianHandler
from petlyuryk.healthcheck import heartbeat_loop, heartbeat_path
from petlyuryk.http import HttpClient
from petlyuryk.lang import Detector, Lexicon, default_scorer
from petlyuryk.lang.lexicon import ExceptionsFile
from petlyuryk.logging import log_event
from petlyuryk.pipeline import Pipeline, ReplyTo, Request
from petlyuryk.resources import Resources, RulesFile, load_resources
from petlyuryk.storage import Storage

logger = logging.getLogger(__name__)

ALLOWED_UPDATES = ["message", "my_chat_member"]
_LEFT_STATUSES = frozenset({"left", "kicked"})


@dataclass(frozen=True, slots=True)
class BotIdentity:
    id: int
    username: str


@dataclass(frozen=True, slots=True)
class Outgoing:
    """Що надіслати: текст у чат, опційно reply і гілка форуму."""

    chat_id: int
    text: str
    reply_to_message_id: int | None = None
    message_thread_id: int | None = None


def trigger_pattern(username: str) -> regex.Pattern[str]:
    """Звертання до бота (як у legacy): ``Петлюрик``/``Петлюрику`` або ``@username``, з комою."""
    return regex.compile(rf"(Петлюрику?|@{regex.escape(username)}),?", regex.IGNORECASE)


def message_to_request(message: Message, me: BotIdentity, started_at: datetime) -> Request | None:
    """``Message`` → ``Request`` або ``None``, якщо повідомлення треба проігнорувати (фільтр 5.1 п.1)."""
    user = message.from_user
    if user is None or user.is_bot or not message.text:
        return None
    if message.forward_origin is not None or message.is_automatic_forward:
        return None
    if message.date < started_at:
        return None

    pattern = trigger_pattern(me.username)
    is_bot_trigger = pattern.search(message.text) is not None
    text = pattern.sub("", message.text, count=1).strip()

    reply_to: ReplyTo | None = None
    original = message.reply_to_message
    # У форумах кожне повідомлення гілки «відповідає» на службове повідомлення створення гілки — це не reply.
    is_topic_root = (
        original is not None and message.is_topic_message and original.message_id == message.message_thread_id
    )
    if original is not None and not is_topic_root:
        author = original.from_user
        reply_to = ReplyTo(
            message_id=original.message_id,
            user_id=author.id if author else 0,
            text=original.text or original.caption or "",
            is_addressed_to_bot=author is not None and author.id == me.id,
        )

    return Request(
        id=message.message_id,
        chat_id=message.chat.id,
        chat_title=message.chat.title,
        is_group=message.chat.type != ChatType.PRIVATE,
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        text=text,
        is_bot_trigger=is_bot_trigger,
        reply_to=reply_to,
    )


def is_bot_added(update: ChatMemberUpdated) -> bool:
    """Бота додали в групу/канал (раніше його там не було)."""
    if update.chat.type == ChatType.PRIVATE:
        return False
    return (
        update.old_chat_member.status in _LEFT_STATUSES
        and update.new_chat_member.status not in _LEFT_STATUSES
    )


def build_pipeline(
    *,
    settings: Settings,
    storage: Storage,
    http: HttpClient,
    detector: LanguageDetector,
    resources: Resources | None = None,
    rules_handler: RulesHandler | None = None,
) -> Pipeline:
    res = resources or load_resources()
    pipeline = Pipeline()
    pipeline.add(rules_handler or RulesHandler(pools=res.pools), name="rules")
    pipeline.add(
        RussianHandler(
            detector,
            res.pools["russian"],
            cooldown_seconds=settings.ru_cooldown_seconds,
            reply_probability=settings.ru_reply_probability,
        ),
        name="russian",
    )
    pipeline.add(
        IntentsHandler(
            storage=storage,
            http=http,
            alerts_url=settings.alerts_url,
            resources=res,
            unaddressed_intents=settings.unaddressed_intent_ids(),
            unaddressed_cooldown=settings.unaddressed_cooldown_seconds,
        ),
        name="intents",
    )
    pipeline.add(DunnoHandler(res), name="dunno")
    return pipeline


EXCEPTIONS_RELOAD_INTERVAL = 60.0


async def watch_exceptions(
    detector: Detector,
    base: Lexicon,
    exceptions: ExceptionsFile,
    interval: float = EXCEPTIONS_RELOAD_INTERVAL,
) -> None:
    """Раз на ``interval`` секунд перечитати файл виключень і, якщо він змінився, підмінити словник."""
    while True:
        await asyncio.sleep(interval)
        try:
            words = await asyncio.to_thread(exceptions.reload_if_changed)
        except Exception:
            logger.exception("exceptions reload failed")
            continue
        if words is not None:
            detector.lexicon = base.with_exceptions(words)
            log_event(logger, logging.INFO, "exceptions_reloaded", count=len(words))


async def watch_rules(
    handler: RulesHandler, rules: RulesFile, interval: float = EXCEPTIONS_RELOAD_INTERVAL
) -> None:
    """Раз на ``interval`` секунд перечитати config/rules.yaml; коректні зміни — одразу в роботу."""
    while True:
        await asyncio.sleep(interval)
        try:
            new_rules = await asyncio.to_thread(rules.reload_if_changed)
        except Exception:
            logger.exception("rules reload failed")
            continue
        if new_rules is not None:
            handler.set_rules(new_rules)
            log_event(logger, logging.INFO, "rules_reloaded", count=len(new_rules))
        elif rules.error:
            log_event(logger, logging.DEBUG, "rules_unchanged_with_error", error=rules.error)


class BotLogic:
    """Усе, що бот робить з повідомленням, крім власне мережі Telegram."""

    def __init__(
        self,
        *,
        me: BotIdentity,
        pipeline: Pipeline,
        storage: Storage,
        welcome: list[str],
        started_at: datetime | None = None,
        choice_fn: Callable[[list[str]], str] = random.choice,
    ) -> None:
        self.me = me
        self.pipeline = pipeline
        self.storage = storage
        self.welcome = welcome
        self.started_at = started_at or datetime.now(UTC)
        self._choice = choice_fn

    async def on_message(self, message: Message) -> Outgoing | None:
        request = message_to_request(message, self.me, self.started_at)
        if request is None:
            return None
        thread_id = message.message_thread_id if message.is_topic_message else None

        if request.text.split("@")[0] == "/start" and (request.is_bot_trigger or not request.is_group):
            return Outgoing(request.chat_id, self._choice(self.welcome), message_thread_id=thread_id)

        try:
            await self.storage.bump_processed(request.chat_id, request.chat_title)
        except Exception:
            logger.exception("bump_processed failed")
        log_event(
            logger, logging.DEBUG, "message", chat=request.chat_id, user=request.user_id, text=request.text
        )

        response = await self.pipeline.process(request)
        if response is None:
            return None
        log_event(
            logger, logging.INFO, "reply", chat=request.chat_id, user=request.user_id, intent=response.intent
        )
        log_event(logger, logging.DEBUG, "reply_text", text=response.text)
        return Outgoing(request.chat_id, response.text, response.reply_to_message_id, thread_id)

    def on_my_chat_member(self, update: ChatMemberUpdated) -> Outgoing | None:
        if not is_bot_added(update):
            if update.new_chat_member.status in _LEFT_STATUSES:
                log_event(logger, logging.INFO, "removed", chat=update.chat.id)
            return None
        log_event(logger, logging.INFO, "added", chat=update.chat.id)
        return Outgoing(update.chat.id, self._choice(self.welcome))

    async def delivered(self, outgoing: Outgoing) -> None:
        try:
            await self.storage.bump_responded(outgoing.chat_id)
        except Exception:
            logger.exception("bump_responded failed")


Sender = Callable[[Outgoing], Awaitable[object]]


async def send_with_retry(send: Sender, outgoing: Outgoing) -> bool:
    """Надіслати; на 429 — один повтор після ``retry_after``. Помилки Telegram логуються, не падають."""
    for attempt in (1, 2):
        try:
            await send(outgoing)
            return True
        except TelegramRetryAfter as exc:
            if attempt == 2:
                break
            log_event(
                logger, logging.WARNING, "rate_limited", chat=outgoing.chat_id, retry_after=exc.retry_after
            )
            await asyncio.sleep(exc.retry_after)
        except TelegramAPIError as exc:
            log_event(logger, logging.WARNING, "send_failed", chat=outgoing.chat_id, error=type(exc).__name__)
            return False
    log_event(logger, logging.WARNING, "send_failed", chat=outgoing.chat_id, error="TelegramRetryAfter")
    return False


def telegram_sender(bot: Bot) -> Sender:
    async def send(outgoing: Outgoing) -> object:
        reply = (
            ReplyParameters(message_id=outgoing.reply_to_message_id, allow_sending_without_reply=True)
            if outgoing.reply_to_message_id is not None
            else None
        )
        return await bot.send_message(
            outgoing.chat_id,
            outgoing.text,
            reply_parameters=reply,
            message_thread_id=outgoing.message_thread_id,
        )

    return send


def build_router(logic: BotLogic, send: Sender) -> Router:
    router = Router(name="petlyuryk")

    async def deliver(outgoing: Outgoing | None) -> None:
        if outgoing is not None and await send_with_retry(send, outgoing):
            await logic.delivered(outgoing)

    @router.message(F.text)
    async def on_text(message: Message) -> None:
        await deliver(await logic.on_message(message))

    @router.my_chat_member()
    async def on_member(update: ChatMemberUpdated) -> None:
        await deliver(logic.on_my_chat_member(update))

    return router


async def run_bot(settings: Settings) -> None:
    """Запуск: сховище, HTTP, детектор, polling. SIGTERM/SIGINT обробляє aiogram, ресурси закриваються."""
    started_at = datetime.now(UTC)
    resources = load_resources()
    bot = Bot(
        token=settings.telegram_token.get_secret_value(),
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
            link_preview=LinkPreviewOptions(is_disabled=True),
            allow_sending_without_reply=True,
        ),
    )
    http = HttpClient()
    storage = Storage(settings.db_path)
    background: list[asyncio.Task[None]] = []
    try:
        await storage.open()
        base_lexicon = Lexicon.default()
        exceptions = ExceptionsFile(settings.exceptions_path)
        detector = Detector(
            lexicon=base_lexicon.with_exceptions(exceptions.words),
            config=settings.detector_config(),
            scorer=await asyncio.to_thread(default_scorer),
        )
        log_event(
            logger, logging.INFO, "exceptions", path=settings.exceptions_path, count=len(exceptions.words)
        )
        rules_file = RulesFile(settings.rules_path, resources.pools)
        rules_handler = RulesHandler(rules_file.rules, resources.pools)
        log_event(logger, logging.INFO, "rules", path=settings.rules_path, count=len(rules_file.rules))
        try:
            me_user = await bot.get_me()
        except TelegramUnauthorizedError:
            log_event(logger, logging.CRITICAL, "invalid_token", hint="перевірте PETLYURYK_TELEGRAM_TOKEN")
            raise SystemExit(1) from None
        me = BotIdentity(id=me_user.id, username=me_user.username or "")
        pipeline = build_pipeline(
            settings=settings,
            storage=storage,
            http=http,
            detector=detector,
            resources=resources,
            rules_handler=rules_handler,
        )
        logic = BotLogic(
            me=me,
            pipeline=pipeline,
            storage=storage,
            welcome=resources.pools["welcome"],
            started_at=started_at,
        )
        dispatcher = Dispatcher()
        dispatcher.include_router(build_router(logic, telegram_sender(bot)))
        await bot.delete_webhook(drop_pending_updates=True)
        background = [
            asyncio.create_task(heartbeat_loop(heartbeat_path(), storage.ping), name="heartbeat"),
            asyncio.create_task(watch_exceptions(detector, base_lexicon, exceptions), name="exceptions"),
            asyncio.create_task(watch_rules(rules_handler, rules_file), name="rules"),
        ]
        log_event(logger, logging.INFO, "ready", bot=me.username, handlers=",".join(pipeline.names))
        await dispatcher.start_polling(bot, allowed_updates=ALLOWED_UPDATES, close_bot_session=False)
    finally:
        log_event(logger, logging.INFO, "shutdown")
        for task in background:
            task.cancel()
        await http.aclose()
        await storage.close()
        await bot.session.close()
