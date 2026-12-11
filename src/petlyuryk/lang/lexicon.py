"""Словники для детектора мови.

Файли лежать у ``petlyuryk/data/lexicon/`` (по слову на рядок, ``#`` — коментар):

- ``ru_words.txt``   — слова, яких немає в українській (что, это, сейчас…);
- ``uk_words.txt``   — українські слова без літер і/ї/є/ґ, яких немає в російській (що, як, буде…);
- ``exceptions.txt`` — слова, на які бот не реагує ніколи (веде власник бота).
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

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
        return cls(
            ru=parse_wordlist(_read_packaged("ru_words.txt")),
            uk=parse_wordlist(_read_packaged("uk_words.txt")),
            exceptions=parse_wordlist(_read_packaged("exceptions.txt")),
        )

    @classmethod
    def from_dir(cls, directory: Path) -> Lexicon:
        def read(name: str) -> frozenset[str]:
            path = directory / name
            return parse_wordlist(path.read_text(encoding="utf-8")) if path.exists() else frozenset()

        return cls(ru=read("ru_words.txt"), uk=read("uk_words.txt"), exceptions=read("exceptions.txt"))

    def without_exceptions(self) -> Lexicon:
        """Той самий словник без виключень власника — для тестів, які не мають залежати від exceptions.txt."""
        return Lexicon(ru=self.ru, uk=self.uk, exceptions=frozenset())

    def with_exceptions(self, extra: frozenset[str] | set[str]) -> Lexicon:
        return Lexicon(
            ru=self.ru, uk=self.uk, exceptions=self.exceptions | {normalize_word(w) for w in extra}
        )
