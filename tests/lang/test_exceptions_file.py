"""Файл виключень власника: config/exceptions.txt, перечитується під час роботи."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from petlyuryk.bot import watch_exceptions
from petlyuryk.config import Settings
from petlyuryk.lang import Detector, Lexicon
from petlyuryk.lang.lexicon import ExceptionsFile

ROOT = Path(__file__).resolve().parents[2]


def test_repo_file_exists_and_parses() -> None:
    words = ExceptionsFile(ROOT / "config" / "exceptions.txt").words
    assert all(w == w.strip().lower() for w in words)


def test_builtin_lexicon_has_no_exceptions() -> None:
    assert Lexicon.default().exceptions == frozenset()


def test_settings_default_path(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("PETLYURYK_TELEGRAM_TOKEN", "t")
    monkeypatch.delenv("PETLYURYK_EXCEPTIONS_PATH", raising=False)
    assert Settings().exceptions_path == Path("config/exceptions.txt")  # type: ignore[call-arg]


def test_missing_file_is_empty(tmp_path: Path) -> None:
    assert ExceptionsFile(tmp_path / "nope.txt").words == frozenset()


def test_reload_only_when_changed(tmp_path: Path) -> None:
    path = tmp_path / "exceptions.txt"
    path.write_text("# коментар\nЧо, щас\n", encoding="utf-8")
    exc = ExceptionsFile(path)
    assert exc.words == {"чо", "щас"}
    assert exc.reload_if_changed() is None
    path.write_text("чо\nваще\nоно\n", encoding="utf-8")
    os.utime(path, (1, 2_000_000_000))  # гарантовано інший mtime
    assert exc.reload_if_changed() == {"чо", "ваще", "оно"}
    path.unlink()
    assert exc.reload_if_changed() == frozenset()


async def test_watch_swaps_detector_lexicon(tmp_path: Path) -> None:
    path = tmp_path / "exceptions.txt"
    path.write_text("", encoding="utf-8")
    base = Lexicon.default()
    exc = ExceptionsFile(path)
    detector = Detector(lexicon=base.with_exceptions(exc.words), scorer=None)
    assert detector.detect("тогда").lang == "RU"

    task = asyncio.create_task(watch_exceptions(detector, base, exc, interval=0.01))
    path.write_text("тогда\n", encoding="utf-8")
    os.utime(path, (1, 2_000_000_000))
    await asyncio.sleep(0.1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert detector.detect("тогда").lang != "RU"
