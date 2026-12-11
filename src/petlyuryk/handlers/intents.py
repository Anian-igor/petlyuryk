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

Поріг ``DEFAULT_THRESHOLD`` = 0.5 підібрано на ``tests/spec/intents.yaml`` (100 % кейсів). Команди
обробляються лише для повідомлень, адресованих боту (див. ``is_addressed``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import regex
from rapidfuzz import fuzz

from petlyuryk.pipeline import Request
from petlyuryk.resources import Resources, load_resources

DEFAULT_THRESHOLD = 0.5

_WORD = regex.compile(r"[\w'@]+")
_ENDING = regex.compile(r"[аеєиіїоуюяьй]+$")
_ADDRESS = frozenset({"петлюрик", "петлюрику"})
# Службові слова не зменшують precision: «петлюрику, на що ти здатен?» ≈ «здатен».
_FILLER = frozenset(
    "ти я а і й та на що шо це же як там по мене тебе мені тобі ну от так вже ще але бо скажи кажу зараз "
    "господи сука котик будь ласка".split()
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
