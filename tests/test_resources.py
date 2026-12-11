"""P02: YAML-дані завантажуються, валідні й нічого не загубили зі старих JSON."""

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from petlyuryk.resources import (
    Intent,
    Resources,
    Rule,
    Trigger,
    load_resources,
    load_rules,
    rule_responses,
)

LEGACY = Path(__file__).resolve().parents[1] / "legacy" / "src" / "data"
needs_legacy = pytest.mark.skipif(not LEGACY.exists(), reason="legacy/ видалено після завершення міграції")


def _legacy(path: str) -> list[str]:
    raw = (LEGACY / path).read_text(encoding="utf-8")
    result: list[str] = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    return result


@pytest.fixture(scope="module")
def res() -> Resources:
    return load_resources()


def test_counts(res: Resources) -> None:
    assert len(load_rules()) == 32  # 32 у старому коді, два kherson злито (31) + anatoliy від власника
    assert len(res.intents) == 35
    assert {i.domain for i in res.intents} == {"core", "chatter", "love", "age", "alert", "market", "warship"}


def test_rule_order_is_preserved(res: Resources) -> None:
    ids = [r.intent for r in load_rules()]
    assert ids[0] == "glory.capitalize"
    assert ids.index("russophobia.short") < ids.index("russophobia.long")
    assert ids.index("putin.short") < ids.index("putin.long")
    assert ids[-1] == "joke.privet"


def test_every_rule_has_responses(res: Resources) -> None:
    for rule in load_rules():
        assert rule_responses(rule, res.pools), rule.intent


def test_every_intent_is_answerable(res: Resources) -> None:
    for intent in res.intents:
        assert res.intent_answers(intent) or intent.handler, intent.id


def test_currency_entity_used(res: Resources) -> None:
    currency = res.entities["currency"]
    assert isinstance(currency, dict) and {"usd", "eur", "btc"} <= set(currency)


@needs_legacy
@pytest.mark.parametrize(
    ("pool", "path"),
    [
        ("hostile_generic", "responses/ua-hostile-generic.json"),
        ("hostile_russian", "responses/ua-hostile-russian.json"),
        ("hostile_piss", "responses/ua-hostile-piss.json"),
        ("hostile_short", "responses/ua-hostile-short.json"),
        ("friendly", "responses/ua-friendly.json"),
        ("dunno_ask", "responses/ua-dunno-ask.json"),
        ("dunno_end", "responses/ua-dunno-end.json"),
        ("anecdote", "responses/ua-anecdote.json"),
        ("hymn", "responses/ua-hymn.json"),
        ("welcome", "responses/ua-welcome.json"),
    ],
)
def test_pool_matches_legacy_json(res: Resources, pool: str, path: str) -> None:
    assert res.pools[pool] == _legacy(path)


@needs_legacy
def test_russian_pool_is_three_hostile_pools_plus_nine(res: Resources) -> None:
    base = res.pools["hostile_generic"] + res.pools["hostile_russian"] + res.pools["hostile_piss"]
    assert res.pools["russian"][: len(base)] == base
    assert len(res.pools["russian"]) == len(base) + 9


@needs_legacy
def test_entities_and_dunno_match_legacy(res: Resources) -> None:
    assert res.entities["insult"] == _legacy("insults/ua.json")
    assert res.entities["praise"] == _legacy("praises/ua.json")
    assert res.dunno.utterances == _legacy("common/ua.json")


@needs_legacy
def test_legacy_regexp_rule_ids_are_all_present(res: Resources) -> None:
    source = (LEGACY.parent / "regexp" / "index.ts").read_text(encoding="utf-8")
    legacy_ids = set(re.findall(r"intent: '([^']+)'", source))
    owner_added = {"anatoliy"}  # правила, які власник додав після міграції
    assert legacy_ids == {r.intent for r in load_rules()} - owner_added


@needs_legacy
def test_legacy_neural_intents_are_all_present(res: Resources) -> None:
    modules = (LEGACY.parent / "neural" / "modules").glob("module-ua-*.ts")
    legacy_ids: set[str] = set()
    for path in modules:
        legacy_ids |= set(re.findall(r"intent: '([^']+)'", path.read_text(encoding="utf-8")))
    legacy_ids.discard("None")
    assert legacy_ids == {i.id for i in res.intents}


def test_invalid_data_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Trigger(match="part", pattern="(незакрита")
    with pytest.raises(ValidationError):
        Trigger(match="oops", pattern="x")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Rule(intent="x", triggers=[Trigger(match="full", pattern="x")])  # немає відповідей
    with pytest.raises(ValidationError):
        Intent(id="x", domain="d", utterances=["a"])  # немає відповідей і handler
    with pytest.raises(ValidationError):
        Resources(
            pools={},
            entities={},
            dunno={"utterances": ["a"]},  # type: ignore[arg-type]
            intents=[Intent(id="x", domain="d", utterances=["a"], answer_pools=["немає"])],
        )
