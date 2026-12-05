"""Currency conversion to INR (or any currency) using a free daily exchange-rate feed."""
import time

import httpx

RATES_URL = "https://open.er-api.com/v6/latest/USD"  # free, no key, updated daily
TTL = 12 * 60 * 60
_state: dict = {"at": 0.0, "rates": None, "date": None}

# Used only if the live feed is unreachable; marked as approximate in results.
FALLBACK = {"USD": 1.0, "INR": 85.0, "EUR": 0.92, "GBP": 0.79, "CAD": 1.38, "SGD": 1.34,
            "AED": 3.67, "AUD": 1.52, "CHF": 0.88, "JPY": 150.0}

PERIOD_PER_YEAR = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}


async def load_rates() -> dict:
    if _state["rates"] and time.time() - _state["at"] < TTL:
        return _state
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            data = (await c.get(RATES_URL)).json()
        if data.get("result") == "success":
            _state.update(at=time.time(), rates=data["rates"], date=data.get("time_last_update_utc"),
                          live=True)
            return _state
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    if not _state["rates"]:
        _state.update(at=time.time(), rates=FALLBACK, date="approximate fallback rates", live=False)
    return _state


def convert(amount: float, from_cur: str, to_cur: str, rates: dict) -> float | None:
    f, t = rates.get((from_cur or "").upper()), rates.get((to_cur or "").upper())
    if not f or not t:
        return None
    return amount / f * t


def to_annual(amount: float | None, period: str) -> float | None:
    mult = PERIOD_PER_YEAR.get(period)
    return amount * mult if amount and mult else None
