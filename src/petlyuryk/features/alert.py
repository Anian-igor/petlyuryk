"""Повітряні тривоги (P17a). Джерело — ``ALERTS_URL`` (vadimklimenko.com), тексти й пороги — як у legacy."""

from __future__ import annotations

import html
import logging

from petlyuryk.http import API_ERROR_TEXT, HttpClient

logger = logging.getLogger(__name__)

CALM_TEXT = "Все спокійно, тривог ніде немає."


async def states_with_alert(http: HttpClient, url: str) -> list[str]:
    """Назви областей з активною тривогою (як у legacy: верхній рівень ``states``, без апострофа)."""
    data = await http.get_json(url, ttl=30)
    states = data["states"]
    return [name.replace("'", "", 1) for name, state in states.items() if state.get("enabled")]


async def alert_all(http: HttpClient, url: str) -> str:
    try:
        states = await states_with_alert(http, url)
    except Exception:
        logger.exception("alert_all failed")
        return API_ERROR_TEXT
    if not states:
        return CALM_TEXT
    title = "<b>СИРЕНИ ЛУНАЮТЬ В НАСТУПНИХ РЕГІОНАХ</b>\n"
    return "\n".join([title, *(html.escape(s) for s in states)])


async def alert_rate(http: HttpClient, url: str) -> str:
    try:
        count = len(await states_with_alert(http, url))
    except Exception:
        logger.exception("alert_rate failed")
        return API_ERROR_TEXT
    if count < 1:
        return CALM_TEXT
    if count < 3:
        return f"Відносно спокійно, сирена лунає у {count} регіонах."
    if count < 6:
        return f"Неспокійно, сирена лунає у {count} регіонах."
    return f"Тривога активна у {count} регіонах, всі в укриття."
