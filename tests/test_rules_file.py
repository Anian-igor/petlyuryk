"""config/rules.yaml: валідація, зрозумілі помилки, перечитування під час роботи."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from petlyuryk.bot import watch_rules
from petlyuryk.handlers.rules import RulesHandler
from petlyuryk.pipeline import Request
from petlyuryk.resources import RulesFile, load_resources, parse_rules

POOLS = load_resources().pools
TOLIK = """
- intent: tolik
  triggers:
  - { match: part, pattern: 'толік', flags: i }
  responses: ['Я тут!']
"""


def touch(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    os.utime(path, (1, path.stat().st_mtime + 10))


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("- intent: x\n  triggers: [", "помилка YAML"),
        ("intent: x", "має бути списком"),
        ("- intent: x\n  triggers:\n  - { match: part, pattern: '(' }\n  responses: [a]", "правило №1 (x)"),
        ("- intent: x\n  triggers:\n  - { match: part, pattern: 'a' }", "правило №1 (x)"),
        ("- intent: x\n  triggers:\n  - { match: part, pattern: 'a' }\n  responses_pool: нема", "немає пулу"),
        (TOLIK + TOLIK, "повторюються назви"),
    ],
)
def test_invalid_rules_explain_error(text: str, error: str) -> None:
    with pytest.raises(ValueError, match=re.escape(error)):
        parse_rules(text, POOLS)


def test_empty_file_is_no_rules() -> None:
    assert parse_rules("# лише коментарі\n", POOLS) == []


def test_missing_file_starts_without_rules(tmp_path: Path) -> None:
    rules = RulesFile(tmp_path / "nope.yaml", POOLS)
    assert rules.rules == [] and rules.error is not None


def test_broken_edit_keeps_previous_rules(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(TOLIK, encoding="utf-8")
    rules = RulesFile(path, POOLS)
    assert [r.intent for r in rules.rules] == ["tolik"]
    assert rules.reload_if_changed() is None  # не змінювався

    touch(path, TOLIK + "\n- intent: broken\n  triggers: [")
    assert rules.reload_if_changed() is None
    assert [r.intent for r in rules.rules] == ["tolik"] and rules.error and "YAML" in rules.error

    touch(path, TOLIK.replace("Я тут!", "Хто кликав?"))
    new = rules.reload_if_changed()
    assert new is not None and new[0].responses == ["Хто кликав?"] and rules.error is None


async def test_watch_applies_new_rules(tmp_path: Path, make_request: Callable[..., Request]) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("", encoding="utf-8")
    rules = RulesFile(path, POOLS)
    handler = RulesHandler(rules.rules, POOLS, use_probability=False)
    assert await handler(make_request(text="Толік, привіт")) is None

    task = asyncio.create_task(watch_rules(handler, rules, interval=0.01))
    touch(path, TOLIK)
    await asyncio.sleep(0.1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    response = await handler(make_request(text="Толік, привіт"))
    assert response is not None and response.text == "Я тут!"


def test_check_config_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from petlyuryk.check_config import main

    good, bad, exc = tmp_path / "good.yaml", tmp_path / "bad.yaml", tmp_path / "exceptions.txt"
    good.write_text(TOLIK, encoding="utf-8")
    bad.write_text("- intent: x\n  triggers: [", encoding="utf-8")
    exc.write_text("чо, щас\n", encoding="utf-8")
    assert main(["--rules", str(good), "--exceptions", str(exc)]) == 0
    assert "правил — 1" in capsys.readouterr().out
    assert main(["--rules", str(bad), "--exceptions", str(exc)]) == 1
    assert "помилка YAML" in capsys.readouterr().out
    assert main(["--rules", str(tmp_path / "nope.yaml"), "--exceptions", str(exc)]) == 1
