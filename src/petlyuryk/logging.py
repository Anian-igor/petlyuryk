"""Логування: stdlib ``logging``, рядок формату ``ts level event key=value``.

Текст повідомлень користувачів логується лише на рівні DEBUG (приватність): використовуйте
``log_event(logger, logging.DEBUG, "message", text=...)`` і не додавайте текст на INFO та вище.
"""

from __future__ import annotations

import json
import logging
import sys

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
DATE_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


def _fmt(value: object) -> str:
    text = str(value)
    if text and not any(c.isspace() or c in '="' for c in text):
        return text
    return json.dumps(text, ensure_ascii=False)


def log_event(logger: logging.Logger, level: int, event: str, **fields: object) -> None:
    """Записати подію у вигляді ``event key=value key2="значення з пробілом"``."""
    if not logger.isEnabledFor(level):
        return
    parts = [event, *(f"{key}={_fmt(value)}" for key, value in fields.items())]
    logger.log(level, " ".join(parts))


def configure_logging(level: str = "INFO") -> None:
    """Налаштувати кореневий логер (stderr). Безпечно викликати повторно."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # httpx/aiogram на INFO надто балакучі й можуть показати токен в URL:
    for noisy in ("httpx", "httpcore", "aiogram"):
        logging.getLogger(noisy).setLevel(max(logging.getLogger().level, logging.WARNING))
