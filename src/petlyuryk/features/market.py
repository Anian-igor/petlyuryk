"""Курси валют (P17a): PrivatBank для USD/EUR, Coinbase для крипти.

Тексти — як у legacy/module-ua-market.ts.
"""

from __future__ import annotations

import asyncio
import logging

from petlyuryk.http import API_ERROR_TEXT, HttpClient

logger = logging.getLogger(__name__)

PRIVATBANK_URL = "https://api.privatbank.ua/p24api/pubinfo?json&exchange&coursid=5"
COINBASE_URL = "https://api.coinbase.com/v2/exchange-rates?currency={code}"


async def rate_privatbank(http: HttpClient, code: str) -> str:
    data = await http.get_json(PRIVATBANK_URL)
    for item in data:
        if str(item.get("ccy", "")).lower() == code.lower():
            return f"{float(item['sale']):.2f}₴"
    raise ValueError(f"PrivatBank не має валюти {code}")


async def rate_coinbase(http: HttpClient, code: str) -> str:
    data = await http.get_json(COINBASE_URL.format(code=code.upper()))
    rate = data["data"]["rates"].get("USD")
    if rate is None:
        raise ValueError(f"Coinbase не має валюти {code}")
    return f"{float(rate):.2f}$"


async def market_all(http: HttpClient) -> str:
    """«курс»: USD/EUR (PrivatBank) і BTC/ETH (Coinbase)."""
    try:
        usd, eur, btc, eth = await asyncio.gather(
            rate_privatbank(http, "usd"),
            rate_privatbank(http, "eur"),
            rate_coinbase(http, "btc"),
            rate_coinbase(http, "eth"),
        )
    except Exception:
        logger.exception("market_all failed")
        return API_ERROR_TEXT
    return f"USD {usd}\nEUR {eur}\nBTC {btc}\nETH {eth}"


async def market_currency(http: HttpClient, code: str | None) -> str:
    """«як там <валюта>»: code — код із сутності currency (uah, usd, btc, ...)."""
    if not code:
        return "Не можу зрозуміти про що ти."
    try:
        match code:
            case "uah":
                return f"За один бакс просять {await rate_privatbank(http, 'usd')}."
            case "usd" | "eur":
                return f"Ціна на даний момент - {await rate_privatbank(http, code)}."
            case "rub":
                return "Стабільно йде на дно."
            case _:
                return f"Ціна на даний момент - {await rate_coinbase(http, code)}."
    except Exception:
        logger.exception("market_currency failed: %s", code)
        return API_ERROR_TEXT
