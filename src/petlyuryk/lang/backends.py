"""Статистичні оцінювачі для фраз без явних ознак мови.

Детектор спершу дивиться на літери, закінчення й словники. Лише коли в тексті
немає жодного маркованого слова, він питає оцінювач: «наскільки це схоже на російську?».

За замовчуванням використовується lingua (пакет ``lingua-language-detector``).
Якщо пакет не встановлено, оцінювача немає, і такі фрази отримують ``UNKNOWN``
(бот на них не реагує — це безпечний бік).
"""

from __future__ import annotations

import logging
from typing import Protocol

log = logging.getLogger(__name__)


class RuScorer(Protocol):
    def ru_probability(self, text: str) -> float:
        """Імовірність (0..1), що текст російською, за умови, що це uk або ru."""
        ...


class LinguaScorer:
    """Обгортка над lingua, обмежена двома мовами."""

    def __init__(self, *, preload: bool = True) -> None:
        from lingua import Language, LanguageDetectorBuilder

        builder = LanguageDetectorBuilder.from_languages(Language.UKRAINIAN, Language.RUSSIAN)
        if preload:
            builder = builder.with_preloaded_language_models()
        self._detector = builder.build()
        self._russian = Language.RUSSIAN

    def ru_probability(self, text: str) -> float:
        return float(self._detector.compute_language_confidence(text, self._russian))


class StaticScorer:
    """Фіксована відповідь — для тестів."""

    def __init__(self, value: float) -> None:
        self.value = value
        self.calls: list[str] = []

    def ru_probability(self, text: str) -> float:
        self.calls.append(text)
        return self.value


def default_scorer() -> RuScorer | None:
    try:
        return LinguaScorer()
    except ImportError:
        log.warning("lingua-language-detector не встановлено: фрази без маркерів будуть UNKNOWN")
        return None
