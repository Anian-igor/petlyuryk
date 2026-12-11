"""P03: файли специфікації читаються, мають правильну форму й посилаються на наявні правила/інтенти."""

from pathlib import Path

import pytest
import yaml

from petlyuryk.resources import load_resources, load_rules

SPEC = Path(__file__).parent / "spec"


def _load(name: str) -> list[dict[str, str]]:
    data = yaml.safe_load((SPEC / name).read_text(encoding="utf-8"))
    assert isinstance(data, list) and data
    return data  # type: ignore[no-any-return]


@pytest.mark.parametrize("name", ["rules.yaml", "intents.yaml", "russian.yaml", "ignored.yaml"])
def test_spec_is_well_formed(name: str) -> None:
    for case in _load(name):
        assert isinstance(case["text"], str) and case["text"]
        assert len(case) == 2, case


def test_rules_spec_refers_to_existing_rules() -> None:
    known = {r.intent for r in load_rules()}
    cases = _load("rules.yaml")
    assert len(cases) >= 117  # 117 зі старих тестів + нові правила власника
    for case in cases:
        assert (case.get("expect_intent") or case.get("not_intent")) in known, case


def test_intents_spec_refers_to_existing_intents() -> None:
    known = {i.id for i in load_resources().intents}
    cases = _load("intents.yaml")
    assert {c["expect_intent"] for c in cases} <= known
    # старі тести покривали майже всі інтенти (крім age та кількох без прикладів)
    assert len({c["expect_intent"] for c in cases}) >= 30


def test_russian_and_ignored_spec_values() -> None:
    assert {c["expect"] for c in _load("russian.yaml")} == {"RU"}
    assert {c["expect_not"] for c in _load("ignored.yaml")} == {"RU"}
