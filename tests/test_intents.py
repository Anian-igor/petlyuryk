from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from petlyuryk.handlers.intents import IntentMatcher, is_addressed, token_similarity, tokenize
from petlyuryk.pipeline import ReplyTo, Request

SPEC = yaml.safe_load((Path(__file__).parent / "spec" / "intents.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def matcher() -> IntentMatcher:
    return IntentMatcher()


def test_spec_accuracy(matcher: IntentMatcher) -> None:
    misses = []
    for case in SPEC:
        found = matcher.match(case["text"])
        if (found.intent if found else None) != case["expect_intent"]:
            misses.append((case["text"], case["expect_intent"], found))
    accuracy = 1 - len(misses) / len(SPEC)
    assert accuracy >= 0.9, misses[:20]
    # на момент P16 — 100 %; якщо впаде нижче, подивіться misses
    assert accuracy == 1.0, misses[:20]


@pytest.mark.parametrize(
    ("text", "intent", "currency"),
    [
        ("Петлюрику, як там долар?", "market.rate.currency", "usd"),
        ("Петлюрику, що по біткоїну", "market.rate.currency", "btc"),
        ("скільки коштує ефіру", "market.rate.currency", "eth"),
        ("Петлюрику, шо по русні?", "warship", None),
        ("Петлюрику, де лунають сирени?", "alert.all", None),
        ("Петлюрику, струмінь!", "reaction.downvote", None),
        ("Петлюрику, ти найкращий", "praise", None),
        ("Петлюрику, дякую тобі", "chatter.thanks", None),
    ],
)
def test_real_phrases(matcher: IntentMatcher, text: str, intent: str, currency: str | None) -> None:
    found = matcher.match(text)
    assert found is not None and found.intent == intent
    assert found.entities.get("currency") == currency


@pytest.mark.parametrize(
    "text", ["Петлюрику, що думаєш про погоду?", "Петлюрику, скинь мем", "Петлюрику, ти гімно"]
)
def test_unrelated_phrases_do_not_match(matcher: IntentMatcher, text: str) -> None:
    found = matcher.match(text)
    assert found is None or found.intent != "chatter.hymn"
    if text != "Петлюрику, ти гімно":
        assert found is None


def test_exact_match_flag(matcher: IntentMatcher) -> None:
    exact = matcher.match("ти лох")
    fuzzy = matcher.match("ти сука бісиш")
    assert exact is not None and exact.exact and exact.score == 1.0
    assert fuzzy is not None and not fuzzy.exact


def test_currency_utterances_need_currency(matcher: IntentMatcher) -> None:
    found = matcher.match("що там ринок")
    assert found is not None and found.intent == "market.rate.all"


def test_tokenize_and_similarity() -> None:
    assert tokenize("Петлюрику, Як ТАМ гривня?!") == ["як", "там", "гривня"]
    assert token_similarity("тривоги", "тривога") == 0.95
    assert token_similarity("гімно", "гімн") == 0.0
    assert token_similarity("бувай", "був") == 0.0


def test_is_addressed(make_request: Callable[..., Request]) -> None:
    assert is_addressed(make_request(is_group=False, is_bot_trigger=False))
    assert is_addressed(make_request(is_group=True, is_bot_trigger=True))
    assert not is_addressed(make_request(is_group=True, is_bot_trigger=False))
    to_bot = ReplyTo(message_id=1, user_id=5, text="Ага.", is_addressed_to_bot=True)
    to_human = ReplyTo(message_id=1, user_id=5, text="ага", is_addressed_to_bot=False)
    assert is_addressed(make_request(is_group=True, is_bot_trigger=False, reply_to=to_bot))
    assert not is_addressed(make_request(is_group=True, is_bot_trigger=False, reply_to=to_human))
