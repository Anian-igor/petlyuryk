"""Точка входу: ``python -m petlyuryk``. Повний запуск бота — у P20."""

from __future__ import annotations

import logging
import sys

from pydantic import ValidationError

from petlyuryk.config import Settings
from petlyuryk.logging import configure_logging, log_event


def load_settings() -> Settings:
    """Прочитати налаштування; без обов'язкових змінних — зрозуміла помилка й вихід з кодом 1."""
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        lines = ["Помилка конфігурації:"]
        for error in exc.errors():
            name = "PETLYURYK_" + ".".join(str(p) for p in error["loc"]).upper()
            problem = "змінну не задано" if error["type"] == "missing" else error["msg"]
            lines.append(f"  {name}: {problem}")
        lines.append("Приклад налаштувань — у файлі .env.example.")
        print("\n".join(lines), file=sys.stderr)
        raise SystemExit(1) from None


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    log_event(logging.getLogger(__name__), logging.INFO, "startup", db_path=settings.db_path)
    raise SystemExit("Бот ще не реалізовано (див. docs/MODERNIZATION_PLAN.md, P20).")


if __name__ == "__main__":
    main()
