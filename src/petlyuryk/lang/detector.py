"""Детектор мови uk/ru для коротких повідомлень у чаті.

Як приймається рішення:

1. Текст нормалізується: нижній регістр, один знак апострофа, без посилань,
   @згадок, #тегів і /команд. Латинські літери-двійники всередині кириличних слів
   замінюються кирилицею (``привiт`` з латинською ``i`` → ``привіт``).
2. Текст у лапках («…», “…”, "…") не враховується, якщо поза лапками є хоча б одне
   українське слово: «Він написав «что вы делаете», я в шоці» — українське повідомлення.
   Якщо поза лапками українських слів немає («Ахахах, «спасибо за внимание»»),
   оцінюється весь текст.
3. Кожне кириличне слово отримує мітку:
   - ``ru`` — літери ы/э/ъ/ё, суто російські закінчення й префікси (-тся, -лся, -ие, -ает,
     -еть, ь після шиплячих, раз-/рас-/от-…) або слово зі словника ``ru_words.txt``;
   - ``uk`` — літери і/ї/є/ґ, апостроф, суто українські сполучення (ць, ьо, -ити, -емо, «життя»…)
     або слово зі словника ``uk_words.txt``;
   - ``exception`` — слово зі словника виключень, ніколи не рахується;
   - ``neutral`` — усе інше (слова, однакові в обох мовах).
4. Рішення:
   - одне слово: ``ru`` → RU, ``uk`` → UK; нейтральне довге слово — питаємо оцінювач
     (lingua) з високим порогом;
   - фраза з маркованими словами: частка українських ``uk / (uk + ru)``;
     якщо вона менша за ``uk_min_share`` (0.85) → RU, інакше UK;
   - фраза лише з нейтральних слів → оцінювач; без оцінювача → UNKNOWN.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from petlyuryk.lang.backends import RuScorer
from petlyuryk.lang.lexicon import APOSTROPHES, Lexicon

Lang = Literal["RU", "UK", "UNKNOWN"]
TokenLabel = Literal["ru", "uk", "neutral", "exception"]


@dataclass(frozen=True, slots=True)
class DetectorConfig:
    uk_min_share: float = 0.85
    """Фраза вважається українською, якщо українських слів серед маркованих не менше цієї частки."""
    ru_min_confidence: float = 0.85
    """Поріг оцінювача для фраз без маркованих слів."""
    ru_single_word_min_confidence: float = 0.9
    """Поріг оцінювача для одного нейтрального слова."""
    single_word_min_letters: int = 4
    """Коротші нейтральні слова оцінювачу не віддаємо: на них він вгадує."""
    min_letters: int = 2
    """Текст, у якому менше кириличних літер, ніколи не RU."""
    ignore_quotes: bool = True
    """Не рахувати цитати, якщо поза лапками є українські слова."""
    require_ru_marker: bool = False
    """Не повертати RU лише за оцінкою lingua: потрібне хоча б одне явно російське слово.

    На експорті реальної групи (2026-12-11) серед повідомлень без російських маркерів було багато
    українських, яких lingua впевнено вважала російськими. Ціна — коротка російська без маркерів
    («Да я шучу») стає UNKNOWN."""


@dataclass(frozen=True, slots=True)
class TokenInfo:
    text: str
    label: TokenLabel
    reason: str


@dataclass(frozen=True, slots=True)
class Detection:
    lang: Lang
    confidence: float
    ru_tokens: int
    uk_tokens: int
    neutral_tokens: int
    reason: str
    tokens: tuple[TokenInfo, ...] = ()

    @property
    def is_russian(self) -> bool:
        return self.lang == "RU"


# --- нормалізація ---------------------------------------------------------------------------

_URL = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+\.\w+", re.IGNORECASE)
_HANDLE = re.compile(r"(?<!\w)[@#/]\w+")
_QUOTED = re.compile(r"«[^«»]*»|„[^„“”]*[“”]|“[^“”]*”|\"[^\"]*\"")
_TOKEN = re.compile(r"[a-zа-яёіїєґ']+")
_CYR = re.compile(r"[а-яёіїєґ]")
_LAT = re.compile(r"[a-z]")
_HOMOGLYPHS = str.maketrans(
    {"a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у", "i": "і", "k": "к"}
)
_APOSTROPHE_TABLE = str.maketrans({ch: "'" for ch in APOSTROPHES})


def tokenize(text: str) -> list[str]:
    """Кириличні слова тексту в нормалізованому вигляді."""
    text = text.lower().translate(_APOSTROPHE_TABLE)
    text = _URL.sub(" ", text)
    text = _HANDLE.sub(" ", text)
    tokens: list[str] = []
    for match in _TOKEN.finditer(text):
        token = match.group().strip("'")
        if not token or not _CYR.search(token):
            continue
        if _LAT.search(token):
            token = _LAT.sub("", token.translate(_HOMOGLYPHS))
        if token:
            tokens.append(token)
    return tokens


# --- мітки слів -----------------------------------------------------------------------------

RU_LETTERS = frozenset("ыэъё")
UK_LETTERS = frozenset("іїєґ")

# (шаблон, мінімальна довжина слова, пояснення). Кожен шаблон перевірено на відсутність
# у звичайних українських словах; якщо знайдете виняток — додайте слово в exceptions.txt.
_RU_PATTERNS: tuple[tuple[re.Pattern[str], int, str], ...] = (
    (re.compile(r"[шжчщ]ь"), 0, "ь після шиплячого"),
    (re.compile(r"тся$"), 0, "закінчення -тся"),
    (re.compile(r"лся$"), 0, "закінчення -лся"),
    (re.compile(r"и[еи]$"), 0, "закінчення -ие/-ии"),
    (re.compile(r"ия$"), 5, "закінчення -ия"),
    (re.compile(r"его$"), 0, "закінчення -его"),
    (re.compile(r"ое$"), 5, "закінчення -ое"),
    (re.compile(r"[кнвдтлшщгхмпбжзс]ая$"), 5, "закінчення -ая"),
    (re.compile(r"[аяуе]ет$"), 4, "закінчення -ает/-ует"),
    (re.compile(r"[аяуе]ют$"), 4, "закінчення -ают/-уют"),
    (re.compile(r"еть$"), 5, "закінчення -еть"),
    (re.compile(r"^раз[бвгджзклмнпрстфхцчшщ]"), 5, "префікс раз-"),
    (re.compile(r"^рас[спктхч]"), 5, "префікс рас-"),
    (re.compile(r"^от[пкдлмнсбз]"), 5, "префікс от-"),
)
# Українські слова, які формально підпадають під російські шаблони вище.
# Шаблон «-ать» свідомо не використовується: розмовні українські інфінітиви
# (чекать, казать, тримать) пишуться так само, як російські.
_RU_PATTERN_EXCLUSIONS = frozenset({"растр", "растра", "растром"})
_UK_PATTERNS: tuple[tuple[re.Pattern[str], int, str], ...] = (
    (re.compile(r"\w'\w"), 0, "апостроф"),
    (re.compile(r"ць"), 0, "сполучення ць"),
    (re.compile(r"ьо"), 0, "сполучення ьо"),
    (re.compile(r"([бвгґджзклмнпрстфхцчшщ])\1[яю]$"), 0, "подвоєний приголосний + я/ю"),
    (re.compile(r"ити$"), 4, "закінчення -ити"),
    (re.compile(r"[ую]вати$"), 0, "закінчення -увати"),
    (re.compile(r"емо$"), 5, "закінчення -емо"),
)


def _ru_signal(token: str, lexicon: Lexicon) -> str | None:
    if RU_LETTERS.intersection(token):
        return "російська літера"
    if token in lexicon.ru:
        return "словник ru"
    if token in _RU_PATTERN_EXCLUSIONS:
        return None
    for pattern, min_len, reason in _RU_PATTERNS:
        if len(token) >= min_len and pattern.search(token):
            return reason
    return None


def _uk_signal(token: str, lexicon: Lexicon) -> str | None:
    if UK_LETTERS.intersection(token):
        return "українська літера"
    if token in lexicon.uk:
        return "словник uk"
    for pattern, min_len, reason in _UK_PATTERNS:
        if len(token) >= min_len and pattern.search(token):
            return reason
    return None


_LAUGH = re.compile(r"[ахпеиіїоую]{4,}")


def _is_interjection(token: str) -> bool:
    """Сміх («ахахах», «хіхіхі») і розтягнуті вигуки («ооооо») — не мова, а звук."""
    if len(token) < 4:
        return False
    if len(set(token)) <= 2:
        return True
    return _LAUGH.fullmatch(token) is not None and token.count("х") >= 2


def label_token(token: str, lexicon: Lexicon) -> TokenInfo:
    if token in lexicon.exceptions:
        return TokenInfo(token, "exception", "виключення")
    if _is_interjection(token):
        return TokenInfo(token, "exception", "сміх/вигук")
    ru = _ru_signal(token, lexicon)
    uk = _uk_signal(token, lexicon)
    if ru and not uk:
        return TokenInfo(token, "ru", ru)
    if uk and not ru:
        return TokenInfo(token, "uk", uk)
    if ru and uk:
        return TokenInfo(token, "neutral", f"суперечливо: {ru} / {uk}")
    return TokenInfo(token, "neutral", "")


# --- детектор -------------------------------------------------------------------------------


class Detector:
    def __init__(
        self,
        lexicon: Lexicon | None = None,
        config: DetectorConfig | None = None,
        scorer: RuScorer | None = None,
    ) -> None:
        self.lexicon = lexicon or Lexicon.default()
        self.config = config or DetectorConfig()
        self.scorer = scorer

    def _tokens_for(self, text: str) -> tuple[list[str], bool]:
        if self.config.ignore_quotes and _QUOTED.search(text):
            outside = tokenize(_QUOTED.sub(" ", text))
            if any(label_token(w, self.lexicon).label == "uk" for w in outside):
                return outside, True
        return tokenize(text), False

    def detect(self, text: str) -> Detection:
        cfg = self.config
        words, quotes_skipped = self._tokens_for(text)
        note = " (цитати пропущено)" if quotes_skipped else ""

        if sum(len(w) for w in words) < cfg.min_letters:
            return Detection("UNKNOWN", 0.0, 0, 0, len(words), "замало кириличних літер" + note)

        infos = tuple(label_token(w, self.lexicon) for w in words)
        ru = sum(1 for i in infos if i.label == "ru")
        uk = sum(1 for i in infos if i.label == "uk")
        neutral = [i.text for i in infos if i.label == "neutral"]

        def result(lang: Lang, confidence: float, reason: str) -> Detection:
            return Detection(lang, round(confidence, 3), ru, uk, len(neutral), reason + note, infos)

        if len(infos) == 1:
            info = infos[0]
            if info.label == "ru":
                return result("RU", 1.0, f"одне слово: {info.reason}")
            if info.label == "uk":
                return result("UK", 1.0, f"одне слово: {info.reason}")
            if info.label == "exception":
                return result("UNKNOWN", 0.0, "одне слово з виключень")
            return self._ask_scorer(
                info.text,
                cfg.ru_single_word_min_confidence,
                result,
                min_letters=cfg.single_word_min_letters,
                what="одне нейтральне слово",
            )

        if ru + uk:
            share = uk / (uk + ru)
            if share < cfg.uk_min_share:
                return result("RU", 1 - share, f"ru={ru} uk={uk}: частка uk {share:.2f} < {cfg.uk_min_share}")
            return result("UK", share, f"ru={ru} uk={uk}: частка uk {share:.2f}")

        if not neutral:
            return result("UNKNOWN", 0.0, "лише слова з виключень")
        return self._ask_scorer(
            " ".join(neutral), cfg.ru_min_confidence, result, what="лише нейтральні слова"
        )

    def _ask_scorer(
        self,
        text: str,
        threshold: float,
        result: Callable[[Lang, float, str], Detection],
        *,
        what: str,
        min_letters: int = 0,
    ) -> Detection:
        if self.scorer is None:
            return result("UNKNOWN", 0.0, f"{what}, оцінювача немає")
        if len(text) < min_letters:
            return result("UNKNOWN", 0.0, f"{what}, закоротке для оцінювача")
        p = self.scorer.ru_probability(text)
        if p >= threshold:
            if self.config.require_ru_marker:
                return result("UNKNOWN", p, f"{what}: оцінювач ru={p:.2f}, але без явно російських слів")
            return result("RU", p, f"{what}: оцінювач ru={p:.2f}")
        if p <= 1 - threshold:
            return result("UK", 1 - p, f"{what}: оцінювач ru={p:.2f}")
        return result("UNKNOWN", max(p, 1 - p), f"{what}: оцінювач не впевнений (ru={p:.2f})")
