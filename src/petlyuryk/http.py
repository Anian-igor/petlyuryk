"""Спільний HTTP-клієнт для зовнішніх API (P17a): таймаут і кеш відповідей у пам'яті.

У старому боті запити до API не мали таймаутів і могли підвісити обробку. Тут кожен ``get_json``
обмежений ``timeout`` секунд загалом (включно з повільною відповіддю), а успішні відповіді кешуються
на ``ttl`` секунд, щоб група з кількома «курс» підряд не смикала API.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx

DEFAULT_TIMEOUT = 5.0
API_ERROR_TEXT = "Щось зламалось, спробуй пізніше."


class HttpClient:
    def __init__(
        self,
        timeout: float = DEFAULT_TIMEOUT,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.timeout = timeout
        self._client = client or httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "petlyuryk-bot/4 (+https://github.com/Anian-igor/petlyuryk)"},
        )
        self._clock = clock
        self._cache: dict[str, tuple[float, Any]] = {}

    async def get_json(self, url: str, ttl: float = 60) -> Any:
        """GET і розбір JSON. Помилки (мережа, таймаут, HTTP ≥ 400, не-JSON) пробрасуються як винятки."""
        now = self._clock()
        cached = self._cache.get(url)
        if cached and cached[0] > now:
            return cached[1]
        async with asyncio.timeout(self.timeout):
            response = await self._client.get(url)
        response.raise_for_status()
        data = response.json()
        if ttl > 0:
            self._cache[url] = (now + ttl, data)
        return data

    def clear_cache(self) -> None:
        self._cache.clear()

    async def aclose(self) -> None:
        await self._client.aclose()
