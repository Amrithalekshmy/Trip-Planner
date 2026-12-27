"""Exchange rates for converting expenses into the trip's currency.

Rates come from open.er-api.com (free, no key, ~160 currencies, updated daily),
with Frankfurter (ECB rates) as a backup. Results are cached in memory for 6 hours.
"""
import time

import httpx

PRIMARY_URL = "https://open.er-api.com/v6/latest/{base}"
BACKUP_URL = "https://api.frankfurter.dev/v1/latest?base={base}"
CACHE_SECONDS = 6 * 60 * 60

# shown in the picker even when the rate service can't be reached
COMMON = ["USD", "EUR", "GBP", "INR", "JPY", "AUD", "CAD", "CHF", "CNY", "SGD", "AED", "THB",
          "IDR", "MYR", "VND", "LKR", "NPR", "TRY", "MXN", "BRL", "ZAR", "NZD", "KRW", "HKD"]

_cache: dict[str, tuple[float, dict[str, float]]] = {}


class RateError(Exception):
    pass


def _fetch(base: str) -> dict[str, float]:
    with httpx.Client(timeout=10) as http:
        try:
            r = http.get(PRIMARY_URL.format(base=base))
            r.raise_for_status()
            data = r.json()
            if data.get("result") == "success":
                return data["rates"]
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        try:
            r = http.get(BACKUP_URL.format(base=base))
            r.raise_for_status()
            return {base: 1.0, **r.json()["rates"]}
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise RateError(f"Exchange rates for {base} are unavailable right now.") from e


def rates(base: str) -> dict[str, float]:
    """All rates for one unit of `base`, e.g. rates("USD")["INR"] == 92.9."""
    base = base.upper()
    hit = _cache.get(base)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    data = _fetch(base)
    _cache[base] = (time.time(), data)
    return data


def rate(from_cur: str, to_cur: str) -> float:
    """Multiply an amount in `from_cur` by this to get `to_cur`."""
    from_cur, to_cur = from_cur.upper(), to_cur.upper()
    if from_cur == to_cur:
        return 1.0
    table = rates(from_cur)
    if to_cur not in table:
        raise RateError(f"No exchange rate from {from_cur} to {to_cur}.")
    return table[to_cur]


def supported() -> list[str]:
    try:
        return sorted(rates("USD"))
    except RateError:
        return sorted(COMMON)
