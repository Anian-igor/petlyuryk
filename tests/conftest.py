"""Спільні фікстури тестів."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from petlyuryk.pipeline import Request

# Правила лежать у config/ поза пакетом; тести беруть файл з репозиторію незалежно від поточної теки.
ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PETLYURYK_RULES_PATH", str(ROOT / "config" / "rules.yaml"))


@pytest.fixture
def make_request() -> Callable[..., Request]:
    """Фабрика ``make_request(**overrides)`` — типовий запит у приватному чаті, адресований боту."""

    def factory(**overrides: Any) -> Request:
        fields: dict[str, Any] = {
            "id": 1,
            "chat_id": 100,
            "chat_title": "Тестовий чат",
            "is_group": False,
            "user_id": 200,
            "username": "tester",
            "first_name": "Тест",
            "text": "Тестовий текст",
            "is_bot_trigger": True,
            "reply_to": None,
        }
        fields.update(overrides)
        return Request(**fields)

    return factory
