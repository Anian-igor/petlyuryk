"""Healthcheck (P21) для Docker.

Бот у фоні раз на ``INTERVAL`` секунд оновлює файл-«серцебиття» (поточний час), але лише якщо SQLite
відповідає. ``python -m petlyuryk.healthcheck`` завершується з кодом 1, якщо файлу немає або він старший
за ``MAX_AGE`` секунд — тоді Docker позначить контейнер як unhealthy. Якщо event loop бота завис,
серцебиття теж зупиняється.

Шлях можна змінити змінною ``PETLYURYK_HEARTBEAT_PATH`` (healthcheck не читає решту конфігурації,
бо в нього немає токена).
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

logger = logging.getLogger(__name__)

INTERVAL = 30.0
MAX_AGE = 90.0
DEFAULT_PATH = Path("/tmp/heartbeat")


def heartbeat_path() -> Path:
    return Path(os.environ.get("PETLYURYK_HEARTBEAT_PATH") or DEFAULT_PATH)


def beat(path: Path, now: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(f"{now if now is not None else time.time():.0f}\n", encoding="utf-8")
    tmp.replace(path)


async def heartbeat_loop(
    path: Path,
    check: Callable[[], Awaitable[bool]] | None = None,
    interval: float = INTERVAL,
) -> None:
    """Нескінченний цикл серцебиття (скасовується при зупинці бота)."""
    while True:
        try:
            if check is None or await check():
                beat(path)
            else:
                logger.warning("healthcheck: перевірка не пройшла, серцебиття пропущено")
        except Exception:
            logger.exception("heartbeat failed")
        await asyncio.sleep(interval)


def is_healthy(path: Path, now: float | None = None, max_age: float = MAX_AGE) -> bool:
    try:
        stamp = float(path.read_text(encoding="utf-8").strip())
    except OSError, ValueError:
        return False
    return (now if now is not None else time.time()) - stamp <= max_age


def main() -> None:
    path = heartbeat_path()
    if is_healthy(path):
        sys.exit(0)
    print(f"unhealthy: серцебиття {path} відсутнє або старше {MAX_AGE:.0f} с", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
