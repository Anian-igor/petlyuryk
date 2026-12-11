"""Regexp-правила (P12): жарти й реакції на ключові слова з ``data/rules.yaml``.

Обгортки ``part/full/start/end`` дослівно повторюють ``legacy/src/regexp/utils.ts``. Правила
перевіряються у порядку файлу, перший збіг виграє; якщо в правила ``probability`` < 1 і випадіння
не відбулося — правило пропускається, і перевірка йде далі (як у старому боті).
"""

from __future__ import annotations

import random
from collections.abc import Callable

import regex

from petlyuryk.pipeline import Request, Response
from petlyuryk.resources import MatchKind, Resources, Rule, load_resources

# Дослівно з legacy/src/regexp/utils.ts:
MSG_START = r"^\s*"
MSG_END = r"\s*(?:\.|\?|,|!)*?$"
MSG_START_OR_SPACER = r"(?:^|\s|\.|\?|,|!)"
MSG_END_OR_SPACER = r"(?:$|\s|\.|\?|,|!)"

_WRAPPERS: dict[MatchKind, tuple[str, str]] = {
    "part": (MSG_START_OR_SPACER, MSG_END_OR_SPACER),
    "full": (MSG_START, MSG_END),
    "start": (MSG_START, MSG_END_OR_SPACER),
    "end": (MSG_START_OR_SPACER, MSG_END),
    "raw": ("", ""),
}


def compile_trigger(match: MatchKind, pattern: str, flags: str) -> regex.Pattern[str]:
    """Скласти регулярку тригера з обгорткою відповідного типу збігу."""
    before, after = _WRAPPERS[match]
    return regex.compile(before + pattern + after, regex.IGNORECASE if "i" in flags else 0)


class RulesHandler:
    """Хендлер конвеєра: перше правило, що спрацювало, дає відповідь."""

    def __init__(
        self,
        resources: Resources | None = None,
        *,
        use_probability: bool = True,
        random_fn: Callable[[], float] = random.random,
        choice_fn: Callable[[list[str]], str] = random.choice,
    ) -> None:
        self._resources = resources or load_resources()
        self._use_probability = use_probability
        self._random = random_fn
        self._choice = choice_fn
        self._compiled: list[tuple[Rule, list[regex.Pattern[str]]]] = [
            (rule, [compile_trigger(t.match, t.pattern, t.flags) for t in rule.triggers])
            for rule in self._resources.rules
        ]

    def find(self, text: str) -> Rule | None:
        """Знайти правило для тексту (з урахуванням probability, якщо воно ввімкнене)."""
        for rule, patterns in self._compiled:
            if not any(p.search(text) for p in patterns):
                continue
            if self._use_probability and rule.probability < 1.0 and self._random() > rule.probability:
                continue
            return rule
        return None

    async def __call__(self, request: Request) -> Response | None:
        rule = self.find(request.text)
        if rule is None:
            return None
        text = self._choice(self._resources.rule_responses(rule))
        return Response(intent=f"regexp.{rule.intent}", text=text, reply_to_message_id=request.id)
