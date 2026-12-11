from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
import respx

from petlyuryk.features.alert import CALM_TEXT, alert_all, alert_rate
from petlyuryk.features.market import COINBASE_URL, PRIVATBANK_URL, market_all, market_currency
from petlyuryk.features.warship import WARSHIP_URL, warship
from petlyuryk.http import API_ERROR_TEXT, DEFAULT_TIMEOUT, HttpClient

ALERTS_URL = "https://alerts.test/statuses.json"
PRIVAT = [
    {"ccy": "EUR", "base_ccy": "UAH", "buy": "48.50000", "sale": "49.50000"},
    {"ccy": "USD", "base_ccy": "UAH", "buy": "44.95000", "sale": "45.55000"},
]


def coinbase(rate: str | None) -> dict[str, object]:
    return {"data": {"currency": "X", "rates": {"USD": rate} if rate else {}}}


@pytest.fixture
async def http() -> AsyncIterator[HttpClient]:
    client = HttpClient(timeout=0.3)
    yield client
    await client.aclose()


@pytest.fixture
def api() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.get(PRIVATBANK_URL).respond(json=PRIVAT)
        router.get(COINBASE_URL.format(code="BTC")).respond(json=coinbase("90123.456"))
        router.get(COINBASE_URL.format(code="ETH")).respond(json=coinbase("3000.1"))
        router.get(COINBASE_URL.format(code="DOGE")).respond(json=coinbase("0.123"))
        yield router


def test_default_timeout_is_five_seconds() -> None:
    assert DEFAULT_TIMEOUT == 5.0


# --- market --------------------------------------------------------------------------------


async def test_market_all(http: HttpClient, api: respx.MockRouter) -> None:
    assert await market_all(http) == "USD 45.55₴\nEUR 49.50₴\nBTC 90123.46$\nETH 3000.10$"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("uah", "За один бакс просять 45.55₴."),
        ("usd", "Ціна на даний момент - 45.55₴."),
        ("eur", "Ціна на даний момент - 49.50₴."),
        ("rub", "Стабільно йде на дно."),
        ("doge", "Ціна на даний момент - 0.12$."),
        (None, "Не можу зрозуміти про що ти."),
    ],
)
async def test_market_currency(
    http: HttpClient, api: respx.MockRouter, code: str | None, expected: str
) -> None:
    assert await market_currency(http, code) == expected


async def test_market_errors(http: HttpClient) -> None:
    with respx.mock:
        respx.get(PRIVATBANK_URL).respond(500)
        respx.get(COINBASE_URL.format(code="BTC")).respond(json=coinbase(None))
        assert await market_currency(http, "usd") == API_ERROR_TEXT
        assert await market_currency(http, "btc") == API_ERROR_TEXT
        assert await market_all(http) == API_ERROR_TEXT


async def test_cache(api: respx.MockRouter) -> None:
    now = [0.0]
    http = HttpClient(clock=lambda: now[0])
    try:
        await market_currency(http, "usd")
        await market_currency(http, "eur")
        assert api.routes[0].call_count == 1
        now[0] = 61
        await market_currency(http, "usd")
        assert api.routes[0].call_count == 2
    finally:
        await http.aclose()


# --- alerts --------------------------------------------------------------------------------


def alerts(enabled: list[str], disabled: tuple[str, ...] = ("Київ",)) -> dict[str, object]:
    states = {name: {"enabled": True, "type:": "state", "districts": {}} for name in enabled}
    states |= {name: {"enabled": False, "type:": "state", "districts": {}} for name in disabled}
    return {"version": 10, "states": states}


async def test_alert_all(http: HttpClient) -> None:
    with respx.mock:
        respx.get(ALERTS_URL).respond(json=alerts(["Луганська область", "Кам'янець & Co"]))
        text = await alert_all(http, ALERTS_URL)
    assert text == "<b>СИРЕНИ ЛУНАЮТЬ В НАСТУПНИХ РЕГІОНАХ</b>\n\nЛуганська область\nКам'янець &amp; Co"


async def test_alert_all_calm(http: HttpClient) -> None:
    with respx.mock:
        respx.get(ALERTS_URL).respond(json=alerts([]))
        assert await alert_all(http, ALERTS_URL) == CALM_TEXT


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, CALM_TEXT),
        (2, "Відносно спокійно, сирена лунає у 2 регіонах."),
        (5, "Неспокійно, сирена лунає у 5 регіонах."),
        (6, "Тривога активна у 6 регіонах, всі в укриття."),
    ],
)
async def test_alert_rate(http: HttpClient, count: int, expected: str) -> None:
    with respx.mock:
        respx.get(ALERTS_URL).respond(json=alerts([f"Область {i}" for i in range(count)]))
        assert await alert_rate(http, ALERTS_URL) == expected


async def test_alert_broken_json(http: HttpClient) -> None:
    with respx.mock:
        respx.get(ALERTS_URL).respond(text="<html>")
        assert await alert_all(http, ALERTS_URL) == API_ERROR_TEXT
        assert await alert_rate(http, ALERTS_URL) == API_ERROR_TEXT


# --- warship -------------------------------------------------------------------------------


async def test_warship(http: HttpClient) -> None:
    payload = {
        "message": "ok",
        "data": {
            "date": "2026-12-11",
            "day": 1387,
            "stats": {"personnel_units": 1200000, "tanks": 11000, "uav_systems": 90000},
            "increase": {"personnel_units": 1000, "tanks": 5},
        },
    }
    with respx.mock:
        respx.get(WARSHIP_URL).respond(json=payload)
        text = await warship(http)
    assert text == (
        "Станом на 2026.12.11 загальні бойові втрати русачків наступні:\n\n"
        "1200000 орків (+1000)\n11000 танків (+5)\n90000 БПЛА (+0)\n\nРусні пизда!"
    )


async def test_warship_network_error(http: HttpClient) -> None:
    with respx.mock:
        respx.get(WARSHIP_URL).mock(side_effect=httpx.ConnectError("down"))
        assert await warship(http) == API_ERROR_TEXT


# --- таймаут: «API не відповідає 10 с» -------------------------------------------------------


async def _hang(request: httpx.Request) -> httpx.Response:
    await asyncio.sleep(10)
    return httpx.Response(200, json={})


async def test_hanging_api_answers_with_error_quickly(http: HttpClient) -> None:
    with respx.mock:
        respx.get(WARSHIP_URL).mock(side_effect=_hang)
        respx.get(ALERTS_URL).mock(side_effect=_hang)
        respx.get(PRIVATBANK_URL).mock(side_effect=_hang)
        started = time.monotonic()
        results = await asyncio.gather(
            warship(http), alert_all(http, ALERTS_URL), market_currency(http, "usd")
        )
        elapsed = time.monotonic() - started
    assert results == [API_ERROR_TEXT] * 3
    # таймаут клієнта в цьому тесті 0.3 с; у проді 5 с, тобто відповідь за ≤ 6 с
    assert elapsed < http.timeout + 1
