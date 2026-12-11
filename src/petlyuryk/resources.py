"""Завантаження YAML-даних бота (відповіді, правила, інтенти) з валідацією.

Дані лежать у пакеті ``petlyuryk.data`` і читаються через ``importlib.resources``, тож працюють і
з вихідників, і зі встановленого пакета (Docker-образ). Усі помилки в даних виявляються при
завантаженні, а не під час роботи бота.
"""

from __future__ import annotations

from functools import cache
from importlib import resources
from typing import Literal, Self

import regex
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

DATA_PACKAGE = "petlyuryk.data"

MatchKind = Literal["part", "full", "start", "end", "raw"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Trigger(_Model):
    """Один тригер regexp-правила (див. заголовок rules.yaml)."""

    match: MatchKind
    pattern: str
    flags: str = ""

    @model_validator(mode="after")
    def _check(self) -> Self:
        unknown = set(self.flags) - {"i", "u"}
        if unknown:
            raise ValueError(f"невідомі прапорці {sorted(unknown)} у {self.pattern!r}")
        try:
            regex.compile(self.pattern, regex.IGNORECASE if "i" in self.flags else 0)
        except regex.error as exc:
            raise ValueError(f"некоректний шаблон {self.pattern!r}: {exc}") from exc
        return self


class Rule(_Model):
    """Regexp-правило: тригери + відповіді (літеральні або з пулу)."""

    intent: str
    triggers: list[Trigger] = Field(min_length=1)
    responses: list[str] = Field(default_factory=list)
    responses_pool: str | None = None
    probability: float = Field(default=1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if bool(self.responses) == bool(self.responses_pool):
            raise ValueError(f"{self.intent}: потрібне рівно одне з responses / responses_pool")
        return self


class Intent(_Model):
    """Інтент для нечіткого зіставлення."""

    id: str
    domain: str
    utterances: list[str] = Field(min_length=1)
    answers: list[str] = Field(default_factory=list)
    answer_pools: list[str] = Field(default_factory=list)
    answer_joined_pool: str | None = None
    handler: str | None = None
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)
    low_score_answer: str | None = None

    @model_validator(mode="after")
    def _has_answer(self) -> Self:
        has_answer = bool(self.answers or self.answer_pools or self.answer_joined_pool)
        if not has_answer and not self.handler:
            raise ValueError(f"{self.id}: немає ні відповідей, ні handler")
        return self


class Dunno(_Model):
    utterances: list[str] = Field(min_length=1)


class IntentsFile(_Model):
    entities: dict[str, list[str] | dict[str, list[str]]]
    dunno: Dunno
    intents: list[Intent]


class Resources(_Model):
    """Усі дані бота, перевірені між собою."""

    pools: dict[str, list[str]]
    rules: list[Rule]
    entities: dict[str, list[str] | dict[str, list[str]]]
    dunno: Dunno
    intents: list[Intent]

    @model_validator(mode="after")
    def _cross_check(self) -> Self:
        errors: list[str] = []
        for name, items in self.pools.items():
            # Порожні рядки дозволені (розділювачі строф гімну), але пул не може бути суцільно порожнім.
            if not any(s.strip() for s in items):
                errors.append(f"пул {name}: порожній")
        for rule in self.rules:
            if rule.responses_pool and rule.responses_pool not in self.pools:
                errors.append(f"правило {rule.intent}: немає пулу {rule.responses_pool}")
        for intent in self.intents:
            used = [*intent.answer_pools, *([intent.answer_joined_pool] if intent.answer_joined_pool else [])]
            errors += [f"інтент {intent.id}: немає пулу {p}" for p in used if p not in self.pools]
            for utterance in intent.utterances:
                for entity in regex.findall(r"@(\w+)", utterance):
                    if entity not in self.entities:
                        errors.append(f"інтент {intent.id}: немає сутності {entity}")
        for label, ids in (
            ("правил", [r.intent for r in self.rules]),
            ("інтентів", [i.id for i in self.intents]),
        ):
            dupes = sorted({x for x in ids if ids.count(x) > 1})
            if dupes:
                errors.append(f"дублікати серед {label}: {dupes}")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def rule_responses(self, rule: Rule) -> list[str]:
        """Відповіді правила (літеральні або з пулу)."""
        return list(rule.responses) if rule.responses else list(self.pools[rule.responses_pool or ""])

    def intent_answers(self, intent: Intent) -> list[str]:
        """Усі можливі відповіді інтенту (без handler-ів і low_score_answer)."""
        result = list(intent.answers)
        for pool in intent.answer_pools:
            result += self.pools[pool]
        if intent.answer_joined_pool:
            result.append("\n".join(self.pools[intent.answer_joined_pool]))
        return result


def read_yaml(name: str) -> object:
    """Прочитати YAML-файл із пакета ``petlyuryk.data``."""
    text = resources.files(DATA_PACKAGE).joinpath(name).read_text(encoding="utf-8")
    return yaml.safe_load(text)


@cache
def load_resources() -> Resources:
    """Завантажити та перевірити responses/rules/intents. Результат кешується."""
    intents = IntentsFile.model_validate(read_yaml("intents.yaml"))
    return Resources(
        pools=read_yaml("responses.yaml"),  # type: ignore[arg-type]
        rules=read_yaml("rules.yaml"),  # type: ignore[arg-type]
        entities=intents.entities,
        dunno=intents.dunno,
        intents=intents.intents,
    )
