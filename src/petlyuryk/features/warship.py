"""Втрати ворога (P17a): russianwarship.rip. Заголовок і підсумок — як у legacy/module-ua-warship.ts.

Перші 7 категорій — зі старого бота; решту додано за реальною відповіддю API (2026-12):
``mlrs, aa_warfare_systems, vehicles_fuel_tanks, warships_cutters, uav_systems, special_military_equip,
atgm_srbm_systems, submarines``. Категорії, яких немає у відповіді, пропускаються.
"""

from __future__ import annotations

import logging

from petlyuryk.http import API_ERROR_TEXT, HttpClient

logger = logging.getLogger(__name__)

WARSHIP_URL = "https://russianwarship.rip/api/v1/statistics/latest"

CATEGORIES: list[tuple[str, str]] = [
    ("personnel_units", "орків"),
    ("tanks", "танків"),
    ("planes", "літаків"),
    ("helicopters", "гелікоптерів"),
    ("armoured_fighting_vehicles", "броньовиків"),
    ("artillery_systems", "гармат"),
    ("cruise_missiles", "ракет"),
    # нові (немає в legacy):
    ("mlrs", "РСЗВ"),
    ("aa_warfare_systems", "засобів ППО"),
    ("uav_systems", "БПЛА"),
    ("vehicles_fuel_tanks", "автомобілів і цистерн"),
    ("warships_cutters", "кораблів і катерів"),
    ("submarines", "підводних човнів"),
    ("special_military_equip", "одиниць спецтехніки"),
    ("atgm_srbm_systems", "ОТРК/ТРК"),
]


async def warship(http: HttpClient) -> str:
    try:
        data = (await http.get_json(WARSHIP_URL, ttl=600))["data"]
        date: str = data["date"]
        stats: dict[str, int] = data["stats"]
        increase: dict[str, int] = data.get("increase") or {}
    except Exception:
        logger.exception("warship failed")
        return API_ERROR_TEXT
    header = f"Станом на {date.replace('-', '.')} загальні бойові втрати русачків наступні:"
    losses = "\n".join(
        f"{stats[key]} {label} (+{increase.get(key, 0)})" for key, label in CATEGORIES if key in stats
    )
    return "\n\n".join([header, losses, "Русні пизда!"])
