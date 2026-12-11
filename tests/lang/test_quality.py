"""Поріг якості детектора на датасеті. Запускається в CI.

Якщо lingua не встановлено, фрази з тегом ``hard_ru`` (російська лише зі спільних слів)
у підрахунок не йдуть: без оцінювача їх розпізнати неможливо.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from petlyuryk.lang import Detector, Lexicon, default_scorer
from petlyuryk.lang.evaluation import evaluate, load_dataset

DATASET = Path(__file__).with_name("dataset.yaml")
MIN_PRECISION = 0.97
MIN_RECALL = 0.90
# Без exceptions.txt (його веде власник) і з налаштуваннями за замовчуванням DetectorConfig:
# поріг міряє якість самого детектора, а не вибір власника.
LEXICON = Lexicon.default().without_exceptions()


@pytest.fixture(scope="module")
def scorer():  # type: ignore[no-untyped-def]
    return default_scorer()


def test_quality(scorer) -> None:  # type: ignore[no-untyped-def]
    skip = frozenset() if scorer else frozenset({"hard_ru"})
    report = evaluate(Detector(lexicon=LEXICON, scorer=scorer), load_dataset(DATASET), skip_tags=skip)
    print(report.format())
    assert report.overall.precision >= MIN_PRECISION, report.format()
    assert report.overall.recall >= MIN_RECALL, report.format()


def test_no_false_alarms_on_ukrainian(scorer) -> None:  # type: ignore[no-untyped-def]
    """Жодне повідомлення з міткою UK не має отримати RU: це найгірша помилка бота."""
    detector = Detector(lexicon=LEXICON, scorer=scorer)
    wrong = [i.text for i in load_dataset(DATASET) if i.label == "UK" and detector.detect(i.text).is_russian]
    assert wrong == []
