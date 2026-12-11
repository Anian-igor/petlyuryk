"""Тривоги на реальній відповіді API (знімок vadimklimenko.com/map/statuses.json від 2026-12-11 ~17:00).

Тоді області мали enabled=false, а тривога була по районах — стара логіка показувала лише Крим,
Севастополь, Луганщину й Київ.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from petlyuryk.features.alert import (
    CALM_TEXT,
    RegionAlert,
    find_region,
    format_alerts,
    format_rate,
    format_region,
    parse_alerts,
)

DATA = json.loads((Path(__file__).parent / "fixtures" / "alerts_2026-12-11.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)


def test_district_alerts_are_counted() -> None:
    alerts = {a.name: a for a in parse_alerts(DATA, NOW)}
    assert set(alerts) == {
        "АР Крим",
        "Севастополь",
        "Луганська область",
        "м. Київ",
        "Дніпропетровська область",
        "Донецька область",
        "Запорізька область",
        "Київська область",
        "Полтавська область",
        "Сумська область",
        "Харківська область",
        "Черкаська область",
        "Чернігівська область",
    }
    assert alerts["Харківська область"].districts[:2] == ("Ізюмський район", "Харківський район")
    assert len(alerts["Харківська область"].districts) == 6
    assert alerts["м. Київ"] == RegionAlert("м. Київ")


def test_long_running_alerts_are_permanent() -> None:
    permanent = {a.name for a in parse_alerts(DATA, NOW) if a.permanent}
    assert permanent == {"АР Крим", "Севастополь", "Луганська область"}


def test_format_lists_only_regions() -> None:
    text = format_alerts(parse_alerts(DATA, NOW))
    assert text.split("\n") == [
        "<b>СИРЕНИ ЛУНАЮТЬ В НАСТУПНИХ РЕГІОНАХ</b>",
        "",
        "Дніпропетровська область",
        "Донецька область",
        "Запорізька область",
        "Київська область",
        "Полтавська область",
        "Сумська область",
        "Харківська область",
        "Черкаська область",
        "Чернігівська область",
        "м. Київ",
        "",
        "<i>Постійна тривога: АР Крим, Севастополь, Луганська область</i>",
    ]


@pytest.mark.parametrize(
    ("text", "region"),
    [
        ("тривога Київ", "м. Київ"),
        ("де тривога в Києві?", "м. Київ"),
        ("тривога київщина", "Київська область"),
        ("тривога в київській області", "Київська область"),
        ("тривога Харків", "Харківська область"),
        ("що на Харківщині", "Харківська область"),
        ("тривога Франик", "Івано-Франківська область"),
        ("тривога Суми", "Сумська область"),
        ("тривога в Криму", "АР Крим"),
        ("тривога Дніпро", "Дніпропетровська область"),
        ("тривога у Львові", "Львівська область"),
        ("тривога", None),
        ("де тривога рівно зараз", None),
        ("кримінальна тривога", None),
    ],
)
def test_find_region(text: str, region: str | None) -> None:
    assert find_region(text) == region


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("тривога Київ", "🔴 Київ — тривога!"),
        (
            "тривога Харків",
            "🔴 Харківська область — тривога: Ізюмський, Харківський, Лозівський, "
            "Богодухівський, Куп'янський, Чугуївський райони.",
        ),
        ("тривога Черкаси", "🔴 Черкаська область — тривога: Золотоніський район."),
        ("тривога Львів", "🟢 Львівська область — тривоги немає."),
        ("тривога Крим", "🔴 АР Крим — тривога (постійна)."),
    ],
)
def test_format_region(text: str, answer: str) -> None:
    region = find_region(text)
    assert region is not None
    assert format_region(region, parse_alerts(DATA, NOW)) == answer


def test_rate_ignores_permanent() -> None:
    alerts = parse_alerts(DATA, NOW)
    assert (
        format_rate(sum(1 for a in alerts if not a.permanent))
        == "Тривога активна у 10 регіонах, всі в укриття."
    )


def test_only_permanent_is_calm() -> None:
    assert format_alerts([RegionAlert("АР Крим", permanent=True)]) == CALM_TEXT
