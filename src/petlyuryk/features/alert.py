"""Повітряні тривоги (P17a). Джерело — ``ALERTS_URL`` (vadimklimenko.com), тексти й пороги — як у legacy.

Відмінність від legacy: зараз API здебільшого оголошує тривогу на рівні **районів**, а поле ``enabled``
області лишається ``false``. Тому область вважається «під тривогою», якщо тривога в ній цілій
або хоча б в одному районі; у списку для часткових тривог перелічено райони.

Тривоги, що тривають понад ``PERMANENT_AFTER`` (окуповані АР Крим, Севастополь, Луганщина — з 2022 р.),
не рахуються в «рівень тривоги» і показуються окремим рядком у кінці списку.

У списку — лише назви областей (рішення власника). Якщо в запиті названо регіон («Петлюрику, тривога
Київ», «де тривога на Харківщині»), бот відповідає лише про нього: є тривога чи немає (з районами).
"""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import regex

from petlyuryk.http import API_ERROR_TEXT, HttpClient

logger = logging.getLogger(__name__)

CALM_TEXT = "Все спокійно, тривог ніде немає."
PERMANENT_AFTER = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class RegionAlert:
    name: str
    districts: tuple[str, ...] = ()  # порожньо — тривога в усій області
    permanent: bool = False


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_alerts(data: dict[str, Any], now: datetime | None = None) -> list[RegionAlert]:
    """Області з активною тривогою (цілою або в окремих районах), у порядку API."""
    current = now or datetime.now(UTC)
    result: list[RegionAlert] = []
    for name, state in data["states"].items():
        if state.get("enabled"):
            since = _parse_time(state.get("enabled_at"))
            permanent = since is not None and current - since > PERMANENT_AFTER
            result.append(RegionAlert(name, permanent=permanent))
            continue
        districts = tuple(d for d, info in (state.get("districts") or {}).items() if info.get("enabled"))
        if districts:
            result.append(RegionAlert(name, districts))
    return result


async def fetch_alerts(http: HttpClient, url: str) -> list[RegionAlert]:
    return parse_alerts(await http.get_json(url, ttl=30))


def _short_district(name: str) -> str:
    return name.removesuffix(" район")


def format_alerts(alerts: list[RegionAlert]) -> str:
    active = [a for a in alerts if not a.permanent]
    permanent = [a for a in alerts if a.permanent]
    if not active:
        return CALM_TEXT
    lines = ["<b>СИРЕНИ ЛУНАЮТЬ В НАСТУПНИХ РЕГІОНАХ</b>", ""]
    lines += [html.escape(alert.name, quote=False) for alert in active]
    if permanent:
        names = ", ".join(html.escape(a.name, quote=False) for a in permanent)
        lines += ["", f"<i>Постійна тривога: {names}</i>"]
    return "\n".join(lines)


def format_rate(count: int) -> str:
    if count < 1:
        return CALM_TEXT
    if count < 3:
        return f"Відносно спокійно, сирена лунає у {count} регіонах."
    if count < 6:
        return f"Неспокійно, сирена лунає у {count} регіонах."
    return f"Тривога активна у {count} регіонах, всі в укриття."


# --- тривога в конкретному регіоні --------------------------------------------------------------

# (префікси слова, назва в API). Порядок важливий: «київщина»/«київська» перевіряються раніше за «київ».
_REGION_PREFIXES: list[tuple[tuple[str, ...], str]] = [
    (("київщин", "київськ"), "Київська область"),
    (("київ", "києв", "kyiv", "kiev"), "м. Київ"),
    (("севастопол",), "Севастополь"),
    (("вінниц", "вінничин", "вінниччин"), "Вінницька область"),
    (("волин", "луцьк"), "Волинська область"),
    (("дніпр", "дніпропетровщин"), "Дніпропетровська область"),
    (("донец", "донеччин", "донбас", "краматорськ", "слов'янськ"), "Донецька область"),
    (("житомир",), "Житомирська область"),
    (("закарпат", "ужгород", "мукачев", "мукачів"), "Закарпатська область"),
    (("запоріж", "запорізьк", "запоріжж"), "Запорізька область"),
    (("франків", "франик", "прикарпат"), "Івано-Франківська область"),
    (("кропивниц", "кіровоград"), "Кіровоградська область"),
    (("луганськ", "луганщин"), "Луганська область"),
    (("львів", "львов", "львівщин"), "Львівська область"),
    (("миколаїв", "миколаєв", "миколаївщин"), "Миколаївська область"),
    (("одес", "одещин"), "Одеська область"),
    (("полтав",), "Полтавська область"),
    (("рівненськ", "рівненщин"), "Рівненська область"),
    (("сумськ", "сумщин"), "Сумська область"),
    (("тернопіл", "тернопол"), "Тернопільська область"),
    (("харків", "харков", "харківщин"), "Харківська область"),
    (("херсон",), "Херсонська область"),
    (("хмельниц", "хмельниччин"), "Хмельницька область"),
    (("черкас", "черкащин"), "Черкаська область"),
    (("чернівц", "буковин"), "Чернівецька область"),
    (("чернігів", "чернігов", "чернігівщин"), "Чернігівська область"),
]
# Слова, які небезпечно шукати за префіксом («рівно», «сума», «кримінал»).
_REGION_WORDS: dict[str, str] = {
    "рівне": "Рівненська область",
    "рівному": "Рівненська область",
    "рівного": "Рівненська область",
    "суми": "Сумська область",
    "сумах": "Сумська область",
    "сум": "Сумська область",
    "крим": "АР Крим",
    "криму": "АР Крим",
    "кримі": "АР Крим",
}
_WORD = regex.compile(r"[\w'’ʼ]+")


def find_region(text: str) -> str | None:
    """Назва регіону (як у API), якщо в тексті згадано місто чи область."""
    for raw in _WORD.findall(text.lower()):
        word = raw.replace("’", "'").replace("ʼ", "'")
        if word in _REGION_WORDS:
            return _REGION_WORDS[word]
        for prefixes, state in _REGION_PREFIXES:
            if word.startswith(prefixes):
                return state
    return None


def _display(state: str) -> str:
    return "Київ" if state == "м. Київ" else state


def format_region(state: str, alerts: list[RegionAlert]) -> str:
    name = html.escape(_display(state), quote=False)
    found = next((a for a in alerts if a.name == state), None)
    if found is None:
        return f"🟢 {name} — тривоги немає."
    if found.permanent:
        return f"🔴 {name} — тривога (постійна)."
    if found.districts:
        parts = ", ".join(html.escape(_short_district(d), quote=False) for d in found.districts)
        suffix = "район" if len(found.districts) == 1 else "райони"
        return f"🔴 {name} — тривога: {parts} {suffix}."
    return f"🔴 {name} — тривога!"


async def alert_all(http: HttpClient, url: str, text: str = "") -> str:
    """«де тривога» — список областей; «тривога Київ» — лише про названий регіон."""
    try:
        alerts = await fetch_alerts(http, url)
    except Exception:
        logger.exception("alert_all failed")
        return API_ERROR_TEXT
    region = find_region(text)
    if region is not None:
        return format_region(region, alerts)
    return format_alerts(alerts)


async def alert_rate(http: HttpClient, url: str) -> str:
    try:
        alerts = await fetch_alerts(http, url)
    except Exception:
        logger.exception("alert_rate failed")
        return API_ERROR_TEXT
    return format_rate(sum(1 for a in alerts if not a.permanent))
