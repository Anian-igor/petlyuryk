"""Спільні фікстури тестів."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from petlyuryk.pipeline import Request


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
