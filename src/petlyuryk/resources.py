"""Завантаження YAML-даних бота з валідацією.

- ``responses.yaml``, ``intents.yaml`` — у пакеті ``petlyuryk.data`` (``importlib.resources``), змінюються
  лише через код;
- ``rules.yaml`` (жарти на ключові слова) — **поза пакетом**, у ``config/rules.yaml``: його веде власник
  бота на своєму сервері, бот перечитує файл під час роботи (``RulesFile``). Шлях — ``PETLYURYK_RULES_PATH``.

Помилки в даних виявляються при завантаженні; помилка в ``rules.yaml`` під час роботи не валить бота —
лишаються попередні правила, а причина пишеться в лог.
"""

from __future__ import annotations

import logging
import os
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Literal, Self

import regex
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

logger = logging.getLogger(__name__)

DATA_PACKAGE = "petlyuryk.data"
DEFAULT_RULES_PATH = Path("config/rules.yaml")


def default_rules_path() -> Path:
    """``PETLYURYK_RULES_PATH`` або ``config/rules.yaml`` відносно поточної теки."""
    return Path(os.environ.get("PETLYURYK_RULES_PATH") or DEFAULT_RULES_PATH)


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
        for intent in self.intents:
            used = [*intent.answer_pools, *([intent.answer_joined_pool] if intent.answer_joined_pool else [])]
            errors += [f"інтент {intent.id}: немає пулу {p}" for p in used if p not in self.pools]
            for utterance in intent.utterances:
                for entity in regex.findall(r"@(\w+)", utterance):
                    if entity not in self.entities:
                        errors.append(f"інтент {intent.id}: немає сутності {entity}")
        ids = [i.id for i in self.intents]
        dupes = sorted({x for x in ids if ids.count(x) > 1})
        if dupes:
            errors.append(f"дублікати серед інтентів: {dupes}")
        if errors:
            raise ValueError("; ".join(errors))
        return self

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
    """Завантажити та перевірити responses/intents (вбудовані в пакет). Результат кешується."""
    intents = IntentsFile.model_validate(read_yaml("intents.yaml"))
    return Resources(
        pools=read_yaml("responses.yaml"),  # type: ignore[arg-type]
        entities=intents.entities,
        dunno=intents.dunno,
        intents=intents.intents,
    )


# --- правила (config/rules.yaml) ------------------------------------------------------------------


def rule_responses(rule: Rule, pools: dict[str, list[str]]) -> list[str]:
    """Відповіді правила (літеральні або з пулу)."""
    return list(rule.responses) if rule.responses else list(pools[rule.responses_pool or ""])


def parse_rules(text: str, pools: dict[str, list[str]]) -> list[Rule]:
    """Розібрати й перевірити вміст rules.yaml. Помилки — ``ValueError`` зі зрозумілим описом."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"помилка YAML: {exc}") from exc
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError("файл має бути списком правил (рядки, що починаються з «- intent: …»)")
    rules: list[Rule] = []
    errors: list[str] = []
    for number, item in enumerate(data, start=1):
        try:
            rules.append(Rule.model_validate(item))
        except ValidationError as exc:
            name = item.get("intent", "?") if isinstance(item, dict) else "?"
            for err in exc.errors():
                where = ".".join(str(p) for p in err["loc"]) or "правило"
                message = str(err["msg"]).removeprefix("Value error, ")
                errors.append(f"правило №{number} ({name}), {where}: {message}")
    for rule in rules:
        if rule.responses_pool and rule.responses_pool not in pools:
            errors.append(f"правило {rule.intent}: немає пулу «{rule.responses_pool}» у responses.yaml")
    ids = [r.intent for r in rules]
    dupes = sorted({x for x in ids if ids.count(x) > 1})
    if dupes:
        errors.append(f"повторюються назви правил: {dupes}")
    if errors:
        raise ValueError("\n".join(errors))
    return rules


def load_rules(path: Path | None = None, pools: dict[str, list[str]] | None = None) -> list[Rule]:
    """Прочитати й перевірити rules.yaml (за замовчуванням — ``default_rules_path()``)."""
    path = path or default_rules_path()
    return parse_rules(path.read_text(encoding="utf-8"), pools or load_resources().pools)


class RulesFile:
    """``config/rules.yaml`` з перечитуванням.

    ``reload_if_changed()`` повертає новий список правил, якщо файл змінився і він коректний; якщо файл
    не змінився або містить помилки — ``None`` (попередні правила лишаються, помилка — в ``error`` і в лозі).
    Відсутній або зламаний файл на старті не валить бота: правил просто немає.
    """

    def __init__(self, path: Path, pools: dict[str, list[str]]) -> None:
        self.path = Path(path)
        self._pools = pools
        self._stamp: tuple[float, int] | None = None
        self.rules: list[Rule] = []
        self.error: str | None = None
        self.reload_if_changed(force=True)

    def _current_stamp(self) -> tuple[float, int] | None:
        try:
            stat = self.path.stat()
        except OSError:
            return None
        return (stat.st_mtime, stat.st_size)

    def reload_if_changed(self, *, force: bool = False) -> list[Rule] | None:
        stamp = self._current_stamp()
        if not force and stamp == self._stamp:
            return None
        self._stamp = stamp
        if stamp is None:
            self.error = f"файл {self.path} не знайдено"
            logger.warning("правила: %s — жартів на ключові слова не буде", self.error)
            if force:
                self.rules = []
            return None
        try:
            rules = parse_rules(self.path.read_text(encoding="utf-8"), self._pools)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            self.error = str(exc)
            logger.error("правила: помилка у %s, лишаю попередні правила:\n%s", self.path, exc)
            return None
        self.error = None
        self.rules = rules
        return rules
