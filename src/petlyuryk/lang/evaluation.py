"""Оцінка якості детектора на розміченому датасеті (``tests/lang/dataset.yaml``)."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from petlyuryk.lang.detector import Detection, Detector


@dataclass(frozen=True, slots=True)
class Item:
    text: str
    label: str
    tag: str
    note: str = ""


@dataclass(slots=True)
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0

    def add(self, expected_ru: bool, predicted_ru: bool) -> None:
        if expected_ru and predicted_ru:
            self.tp += 1
        elif predicted_ru:
            self.fp += 1
        elif expected_ru:
            self.fn += 1
        else:
            self.tn += 1

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def total(self) -> int:
        return self.tp + self.fp + self.fn + self.tn


@dataclass(slots=True)
class Report:
    overall: Counts = field(default_factory=Counts)
    by_tag: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    errors: list[tuple[Item, Detection]] = field(default_factory=list)

    def format(self) -> str:
        lines = [
            f"Усього: {self.overall.total}  precision(RU)={self.overall.precision:.3f}  "
            f"recall(RU)={self.overall.recall:.3f}  (tp={self.overall.tp} fp={self.overall.fp} "
            f"fn={self.overall.fn})",
            "",
            f"{'тег':<14}{'n':>5}{'prec':>8}{'recall':>8}{'fp':>5}{'fn':>5}",
        ]
        for tag, c in sorted(self.by_tag.items()):
            lines.append(f"{tag:<14}{c.total:>5}{c.precision:>8.2f}{c.recall:>8.2f}{c.fp:>5}{c.fn:>5}")
        if self.errors:
            lines += ["", "Помилки:"]
            for item, det in self.errors:
                kind = "ХИБНЕ RU" if det.is_russian else "ПРОПУСК"
                lines.append(
                    f"  [{kind}] {item.text!r} (очікувано {item.label}, тег {item.tag}) → {det.reason}"
                )
        return "\n".join(lines)


def load_dataset(path: Path) -> list[Item]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        Item(
            text=str(i["text"]), label=str(i["label"]), tag=str(i.get("tag", "")), note=str(i.get("note", ""))
        )
        for i in data["items"]
    ]


def evaluate(detector: Detector, items: list[Item], *, skip_tags: frozenset[str] = frozenset()) -> Report:
    report = Report()
    for item in items:
        if item.tag in skip_tags:
            continue
        det = detector.detect(item.text)
        expected_ru = item.label == "RU"
        report.overall.add(expected_ru, det.is_russian)
        report.by_tag[item.tag].add(expected_ru, det.is_russian)
        if expected_ru != det.is_russian:
            report.errors.append((item, det))
    return report


def export_review_csv(detector: Detector, items: list[Item], path: Path) -> None:
    """CSV для перевірки власником: text, label, tag, detector, comment. UTF-8 з BOM для Excel."""
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["text", "label", "tag", "detector", "comment"])
        for item in items:
            writer.writerow([item.text, item.label, item.tag, detector.detect(item.text).lang, item.note])
