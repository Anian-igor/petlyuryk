from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from petlyuryk.handlers.rules import RulesHandler
from petlyuryk.pipeline import Request
from petlyuryk.resources import load_resources

SPEC = yaml.safe_load((Path(__file__).parent / "spec" / "rules.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def handler() -> RulesHandler:
    return RulesHandler(use_probability=False)


@pytest.mark.parametrize(
    "case", SPEC, ids=lambda c: f"{c.get('expect_intent') or '!' + c['not_intent']}:{c['text']}"
)
def test_spec_case(handler: RulesHandler, case: dict[str, str]) -> None:
    rule = handler.find(case["text"])
    found = rule.intent if rule else None
    if "expect_intent" in case:
        assert found == case["expect_intent"]
    else:
        assert found != case["not_intent"]


def test_spec_is_complete() -> None:
    assert len(SPEC) >= 117  # 117 зі старих тестів + нові правила власника


async def test_handler_builds_response(handler: RulesHandler, make_request: Callable[..., Request]) -> None:
    response = await handler(make_request(id=42, text="Слава Україні!"))
    assert response is not None
    assert (response.intent, response.text, response.reply_to_message_id) == (
        "regexp.glory.ukraine",
        "Героям Слава!",
        42,
    )


async def test_no_match_returns_none(handler: RulesHandler, make_request: Callable[..., Request]) -> None:
    assert await handler(make_request(text="Нічого особливого")) is None


async def test_pool_based_rule_uses_pool(make_request: Callable[..., Request]) -> None:
    h = RulesHandler(use_probability=False, choice_fn=lambda items: items[0])
    response = await h(make_request(text="Пиздюрику, привіт"))
    assert response is not None and response.intent == "regexp.huyryk"
    assert response.text in load_resources().pools["hostile_short"]


def test_case_sensitive_rule(handler: RulesHandler) -> None:
    rule = handler.find("ця ваша україна")
    assert rule is not None and rule.intent == "glory.capitalize"
    other = handler.find("Україна")
    assert other is not None and other.intent == "glory.over"


def test_emoji_rule(handler: RulesHandler) -> None:
    rule = handler.find("👍 👍 👍")
    assert rule is not None and rule.intent == "yermak"
    assert handler.find("👍👍") is None


@pytest.mark.parametrize(("roll", "expected"), [(0.1, "joke.ni.greetings"), (0.9, None)])
def test_probability_skips_rule(roll: float, expected: str | None) -> None:
    h = RulesHandler(use_probability=True, random_fn=lambda: roll)
    rule = h.find("ні")
    assert (rule.intent if rule else None) == expected


def test_probability_disabled_always_fires() -> None:
    h = RulesHandler(use_probability=False, random_fn=lambda: 0.99)
    rule = h.find("ні")
    assert rule is not None and rule.intent == "joke.ni.greetings"
