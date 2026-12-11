"""Розпізнавання команд/балачок (P16): нечітке зіставлення тексту з ``utterances`` з ``data/intents.yaml``.

Алгоритм (замінює класифікатор NLP.js зі старої версії):

1. Нормалізація: нижній регістр, апострофи, слова (``\\w``), звертання «Петлюрик(у)» відкидається.
2. Сутність ``currency``: слово, що збігається з синонімом валюти (або синонім + до 2 літер закінчення,
   напр. «біткоїну»), замінюється на ``@currency``; код валюти — у ``entities``.
3. Точний збіг нормалізованого тексту з прикладом → score 1.0.
4. Інакше для кожного прикладу рахується F1 по словах: recall — яку частку слів прикладу знайдено в
   тексті, precision — яку частку змістовних слів тексту (без службових) покрито прикладом. Слова
   порівнюються так: однакові → 1.0; однакова основа після відкидання голосних закінчень (обидва слова
   мали закінчення: «тривоги»/«тривога») → 0.95; для слів від 5 літер — ``rapidfuzz.fuzz.ratio`` ≥ 85
   (одруківки). Перемагає найбільший score, за рівності — довший приклад (конкретніший).
5. Приклади з ``@currency`` розглядаються лише тоді, коли в тексті знайдено валюту.
6. Текст, що точно дорівнює фразі з ``dunno.utterances`` (і не є прикладом інтенту), — не команда.

Поріг ``DEFAULT_THRESHOLD`` = 0.5 підібрано на ``tests/spec/intents.yaml`` (100 % кейсів). Команди
обробляються лише для повідомлень, адресованих боту (див. ``is_addressed``).
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import regex
from rapidfuzz import fuzz

from petlyuryk.features.age import age_answer
from petlyuryk.features.alert import alert_all, alert_rate
from petlyuryk.features.market import market_all, market_currency
from petlyuryk.features.stats import stats_answer
from petlyuryk.features.warship import warship
from petlyuryk.http import HttpClient
from petlyuryk.pipeline import Request, Response
from petlyuryk.resources import Intent, Resources, load_resources
from petlyuryk.storage import Storage

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 0.5

_WORD = regex.compile(r"[\w'@]+")
_ENDING = regex.compile(r"[аеєиіїоуюяьй]+$")
_ADDRESS = frozenset({"петлюрик", "петлюрику"})
# Службові слова не зменшують precision: «петлюрику, на що ти здатен?» ≈ «здатен».
_FILLER = frozenset(
    "ти я а і й та на що шо це же як там по мене тебе мені тобі ну от так вже ще але бо скажи кажу зараз "
    "господи сука котик будь ласка в у з із до".split()
)
CURRENCY_PLACEHOLDER = "@currency"


@dataclass(frozen=True, slots=True)
class IntentMatch:
    intent: str
    score: float
    entities: dict[str, str] = field(default_factory=dict)
    exact: bool = False


def tokenize(text: str) -> list[str]:
    """Слова тексту в нижньому регістрі, без звертання до бота."""
    text = text.lower().replace("’", "'").replace("ʼ", "'").replace("`", "'")
    return [t for t in _WORD.findall(text) if t not in _ADDRESS]


def _stem(token: str) -> str:
    stem = _ENDING.sub("", token)
    return stem if len(stem) >= 3 else token


def token_similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if a.startswith("@") or b.startswith("@"):
        return 0.0
    sa, sb = _stem(a), _stem(b)
    if sa == sb and sa != a and sb != b:
        return 0.95
    if min(len(a), len(b)) >= 5:
        ratio = fuzz.ratio(a, b) / 100
        if ratio >= 0.85:
            return ratio
    return 0.0


def _f1(text_tokens: list[str], content: list[str], utterance: list[str]) -> float:
    recall = sum(max((token_similarity(u, t) for t in text_tokens), default=0.0) for u in utterance)
    recall /= len(utterance)
    if not content:
        precision = recall
    else:
        precision = sum(max(token_similarity(t, u) for u in utterance) for t in content) / len(content)
    if recall == 0 or precision == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


class IntentMatcher:
    def __init__(self, resources: Resources | None = None, threshold: float = DEFAULT_THRESHOLD) -> None:
        res = resources or load_resources()
        self.threshold = threshold
        currency = res.entities.get("currency", {})
        self._currency: list[tuple[str, str]] = (
            [(syn.lower(), code) for code, syns in currency.items() for syn in syns]
            if isinstance(currency, dict)
            else []
        )
        self._utterances: list[tuple[str, str, list[str]]] = []
        for intent in res.intents:
            for utterance in intent.utterances:
                tokens = tokenize(utterance)
                if tokens:
                    self._utterances.append((intent.id, " ".join(tokens), tokens))
        # Звичайні фрази зі старого None-інтенту («все», «ясно», «гімно»…): якщо текст точно
        # дорівнює такій фразі й не є прикладом жодного інтенту — це не команда.
        self._dunno = frozenset(" ".join(tokenize(u)) for u in res.dunno.utterances)

    def _currency_code(self, token: str) -> str | None:
        for synonym, code in self._currency:
            if token == synonym or (
                len(synonym) >= 4 and token.startswith(synonym) and len(token) - len(synonym) <= 2
            ):
                return code
        return None

    def extract_entities(self, tokens: list[str]) -> tuple[list[str], dict[str, str]]:
        """Замінити першу знайдену валюту на ``@currency``."""
        entities: dict[str, str] = {}
        result: list[str] = []
        for token in tokens:
            code = None if "currency" in entities else self._currency_code(token)
            if code:
                entities["currency"] = code
                result.append(CURRENCY_PLACEHOLDER)
            else:
                result.append(token)
        return result, entities

    def best(self, text: str) -> IntentMatch | None:
        """Найкращий інтент незалежно від порогу (None — якщо жодного слова не збіглося)."""
        tokens, entities = self.extract_entities(tokenize(text))
        if not tokens:
            return None
        normalized = " ".join(tokens)
        for intent, utterance, _ in self._utterances:
            if utterance == normalized:
                return IntentMatch(intent, 1.0, entities, exact=True)
        if normalized in self._dunno:
            return None
        content = [t for t in tokens if t not in _FILLER]
        best: tuple[float, int, str] = (0.0, 0, "")
        for intent, _, utterance_tokens in self._utterances:
            if CURRENCY_PLACEHOLDER in utterance_tokens and not entities:
                continue
            score = _f1(tokens, content, utterance_tokens)
            if (score, len(utterance_tokens)) > best[:2]:
                best = (score, len(utterance_tokens), intent)
        if not best[2]:
            return None
        return IntentMatch(best[2], best[0], entities)

    def match(self, text: str) -> IntentMatch | None:
        """Інтент, якщо score ≥ порогу."""
        found = self.best(text)
        return found if found and found.score >= self.threshold else None


def is_addressed(request: Request) -> bool:
    """Команди обробляються в приваті, при звертанні «Петлюрику» або у відповідь на повідомлення бота."""
    if not request.is_group or request.is_bot_trigger:
        return True
    return request.reply_to is not None and request.reply_to.is_addressed_to_bot


# --- виконання інтентів (P17c) ----------------------------------------------------------------

LOW_SCORE_ANSWER = "Мені здалось, чи ти биканув?"

# Інформаційні команди, на які бот відповідає в групі й без звертання (рішення власника 2026-12-11).
DEFAULT_UNADDRESSED_INTENTS = (
    "warship",
    "alert.all",
    "alert.rate",
    "market.rate.all",
    "market.rate.currency",
)
# Без звертання команда має бути коротким повідомленням і впевнено збігатися з прикладом —
# щоб «ця русня знову обстріляла Харків» не викликало статистику втрат.
UNADDRESSED_MAX_WORDS = 4
UNADDRESSED_MIN_SCORE = 0.6


class IntentsHandler:
    """Хендлер конвеєра: розпізнає інтент і формує відповідь (статичну або через функцію ``handler``).

    Працює для адресованих боту повідомлень (``is_addressed``). Інтенти з ``unaddressed_intents``
    («русня», «тривога Київ», «курс») спрацьовують у групі й без звертання — якщо повідомлення коротке
    (до ``UNADDRESSED_MAX_WORDS`` змістовних слів), збіг упевнений (score ≥ ``UNADDRESSED_MIN_SCORE``),
    і та сама команда в цьому чаті не відповідала без звертання останні ``unaddressed_cooldown`` секунд.
    Логіка реакцій, «nice try» і низького score — дослівно з legacy/src/neural/modules/module-ua-core.ts.
    """

    def __init__(
        self,
        *,
        storage: Storage,
        http: HttpClient,
        alerts_url: str,
        resources: Resources | None = None,
        matcher: IntentMatcher | None = None,
        random_fn: Callable[[], float] = random.random,
        choice_fn: Callable[[list[str]], str] = random.choice,
        unaddressed_intents: Iterable[str] = DEFAULT_UNADDRESSED_INTENTS,
        unaddressed_cooldown: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._res = resources or load_resources()
        self._matcher = matcher or IntentMatcher(self._res)
        self._intents = {intent.id: intent for intent in self._res.intents}
        self._storage = storage
        self._http = http
        self._alerts_url = alerts_url
        self._random = random_fn
        self._choice = choice_fn
        self._unaddressed = frozenset(unaddressed_intents)
        unknown = self._unaddressed - set(self._intents)
        if unknown:
            raise ValueError(f"невідомі інтенти для роботи без звертання: {sorted(unknown)}")
        self._unaddressed_cooldown = unaddressed_cooldown
        self._clock = clock
        self._last_unaddressed: dict[tuple[int, str], float] = {}

    def _allowed_unaddressed(self, request: Request, found: IntentMatch) -> bool:
        if found.intent not in self._unaddressed or found.score < UNADDRESSED_MIN_SCORE:
            return False
        words = [t for t in tokenize(request.text) if t not in _FILLER]
        if len(words) > UNADDRESSED_MAX_WORDS:
            return False
        key = (request.chat_id, found.intent)
        now = self._clock()
        last = self._last_unaddressed.get(key)
        if last is not None and now - last < self._unaddressed_cooldown:
            return False
        self._last_unaddressed[key] = now
        return True

    async def __call__(self, request: Request) -> Response | None:
        addressed = is_addressed(request)
        if not addressed and not self._unaddressed:
            return None
        found = self._matcher.match(request.text)
        if found is None:
            return None
        if not addressed and not self._allowed_unaddressed(request, found):
            return None
        intent = self._intents[found.intent]
        text, reply_to = await self._answer(intent, found, request)
        text = text.strip()
        if not text:
            return None
        return Response(intent=f"intent.{intent.id}", text=text, reply_to_message_id=reply_to)

    def _pick(self, intent: Intent) -> str:
        answers = self._res.intent_answers(intent)
        return self._choice(answers) if answers else ""

    def _low_score(self, intent: Intent, found: IntentMatch) -> bool:
        return intent.min_score is not None and found.score < intent.min_score

    async def _answer(self, intent: Intent, found: IntentMatch, request: Request) -> tuple[str, int | None]:
        own = request.id
        match intent.handler:
            case None:
                if self._low_score(intent, found):
                    return intent.low_score_answer or "", own
                return self._pick(intent), own
            case "reaction_upvote":
                return self._upvote(intent, found, request)
            case "reaction_downvote":
                return await self._downvote(intent, found, request)
            case "stats":
                return (await stats_answer(request, self._storage) or ""), own
            case "who_me":
                if self._random() > 0.2:
                    return f"Ти - {request.first_name or request.username or 'хуй знає хто'}.", own
                return "Ти - лох.", own
            case "age":
                return age_answer(request), own
            case "alert_all":
                return await alert_all(self._http, self._alerts_url, request.text), own
            case "alert_rate":
                return await alert_rate(self._http, self._alerts_url), own
            case "market_all":
                return await market_all(self._http), own
            case "market_currency":
                return await market_currency(self._http, found.entities.get("currency")), own
            case "warship":
                return await warship(self._http), own
            case unknown:
                raise ValueError(f"невідомий handler {unknown!r} в інтенті {intent.id}")

    def _upvote(self, intent: Intent, found: IntentMatch, request: Request) -> tuple[str, int | None]:
        """«тут база» у відповідь на чуже повідомлення → похвала автору; без reply — «nice try» собі."""
        text = "" if self._low_score(intent, found) else self._pick(intent)
        if request.reply_to is not None:
            return text, request.reply_to.message_id
        nice_try = self._choice(self._res.pools["nice_try_upvote"])
        return f"{nice_try} {self._choice(self._res.pools['hostile_piss'])}", request.id

    async def _downvote(self, intent: Intent, found: IntentMatch, request: Request) -> tuple[str, int | None]:
        """«струмінь» у відповідь на повідомлення → струмінь автору; на повідомлення бота — «nice try».

        Лічильник струменів чату збільшується завжди (як у legacy).
        """
        text = "" if self._low_score(intent, found) else self._pick(intent)
        reply_to: int | None = request.id
        if request.reply_to is not None:
            reply_to = request.reply_to.message_id
            if request.reply_to.is_addressed_to_bot:
                reply_to = request.id
                text = f"{self._choice(self._res.pools['nice_try_downvote'])} {text}"
        try:
            await self._storage.bump_piss(request.chat_id, request.chat_title)
        except Exception:
            logger.exception("bump_piss failed")
        return text, reply_to
