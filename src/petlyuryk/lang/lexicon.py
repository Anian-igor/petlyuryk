"""Словники для детектора мови (по слову на рядок або через кому, ``#`` — коментар).

Вбудовані в пакет (``petlyuryk/data/lexicon/``), змінюються лише через код:

- ``ru_words.txt`` — слова, яких немає в українській (что, это, сейчас…);
- ``uk_words.txt`` — українські слова без літер і/ї/є/ґ, яких немає в російській (що, як, буде…).

Окремо, поза пакетом — ``config/exceptions.txt``: слова, на які бот не реагує ніколи. Його веде власник
бота на своєму сервері; бот перечитує файл під час роботи (``ExceptionsFile``), шлях задає
``PETLYURYK_EXCEPTIONS_PATH``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

logger = logging.getLogger(__name__)

APOSTROPHES = "’ʼ`‘ʹ′"


def normalize_word(word: str) -> str:
    """Нижній регістр і єдиний знак апострофа."""
    word = word.strip().lower()
    for ch in APOSTROPHES:
        word = word.replace(ch, "'")
    return word


def parse_wordlist(text: str) -> frozenset[str]:
    words: set[str] = set()
    for raw in text.splitlines():
        line = raw.split("#", 1)[0]
        for part in line.split(","):
            word = normalize_word(part)
            if word:
                words.add(word)
    return frozenset(words)


def _read_packaged(name: str) -> str:
    return resources.files("petlyuryk.data.lexicon").joinpath(name).read_text(encoding="utf-8")


@dataclass(frozen=True, slots=True)
class Lexicon:
    ru: frozenset[str]
    uk: frozenset[str]
    exceptions: frozenset[str]

    @classmethod
    def default(cls) -> Lexicon:
        """Вбудовані словники ru/uk, без виключень (їх додає ``with_exceptions``)."""
        return cls(
            ru=parse_wordlist(_read_packaged("ru_words.txt")),
            uk=parse_wordlist(_read_packaged("uk_words.txt")),
            exceptions=frozenset(),
        )

    @classmethod
    def from_dir(cls, directory: Path) -> Lexicon:
        def read(name: str) -> frozenset[str]:
            path = directory / name
            return parse_wordlist(path.read_text(encoding="utf-8")) if path.exists() else frozenset()

        return cls(ru=read("ru_words.txt"), uk=read("uk_words.txt"), exceptions=read("exceptions.txt"))

    def without_exceptions(self) -> Lexicon:
        """Той самий словник без виключень власника."""
        return Lexicon(ru=self.ru, uk=self.uk, exceptions=frozenset())

    def with_exceptions(self, extra: frozenset[str] | set[str]) -> Lexicon:
        return Lexicon(
            ru=self.ru, uk=self.uk, exceptions=self.exceptions | {normalize_word(w) for w in extra}
        )


class ExceptionsFile:
    """``exceptions.txt`` власника з перечитуванням: ``reload_if_changed()`` повертає нові слова, якщо
    файл змінився (за mtime і розміром) з минулої перевірки, інакше ``None``. Відсутній файл — порожній
    список (з попередженням у лог), а не помилка: бот має працювати й без нього."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._clock = clock
        self._stamp: tuple[float, int] | None = None
        self.words: frozenset[str] = frozenset()
        self.reload_if_changed(force=True)

    def _current_stamp(self) -> tuple[float, int] | None:
        try:
            stat = self.path.stat()
        except OSError:
            return None
        return (stat.st_mtime, stat.st_size)

    def reload_if_changed(self, *, force: bool = False) -> frozenset[str] | None:
        stamp = self._current_stamp()
        if not force and stamp == self._stamp:
            return None
        self._stamp = stamp
        if stamp is None:
            logger.warning("файл виключень %s не знайдено — виключень немає", self.path)
            self.words = frozenset()
        else:
            try:
                self.words = parse_wordlist(self.path.read_text(encoding="utf-8"))
            except OSError, UnicodeDecodeError:
                logger.exception("не вдалося прочитати %s — лишаю попередні виключення", self.path)
                return None
        return self.words
