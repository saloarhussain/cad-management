import re
import time
from typing import Any, Dict, Optional, Tuple
import requests

GLOBAL_CURRENCIES = [
    {"label": "US Dollar", "code": "USD", "symbol": "$"},
    {"label": "Euro", "code": "EUR", "symbol": "€"},
    {"label": "British Pound", "code": "GBP", "symbol": "£"},
    {"label": "Indian Rupee", "code": "INR", "symbol": "₹"},
    {"label": "Australian Dollar", "code": "AUD", "symbol": "A$"},
    {"label": "Canadian Dollar", "code": "CAD", "symbol": "C$"},
    {"label": "Singapore Dollar", "code": "SGD", "symbol": "S$"},
    {"label": "UAE Dirham", "code": "AED", "symbol": "د.إ"},
    {"label": "Saudi Riyal", "code": "SAR", "symbol": "﷼"},
    {"label": "Japanese Yen", "code": "JPY", "symbol": "¥"},
    {"label": "Chinese Yuan", "code": "CNY", "symbol": "¥"},
    {"label": "Swiss Franc", "code": "CHF", "symbol": "CHF"},
    {"label": "South African Rand", "code": "ZAR", "symbol": "R"},
    {"label": "New Zealand Dollar", "code": "NZD", "symbol": "NZ$"},
    {"label": "Mexican Peso", "code": "MXN", "symbol": "$"},
    {"label": "Brazilian Real", "code": "BRL", "symbol": "R$"},
    {"label": "Swedish Krona", "code": "SEK", "symbol": "kr"},
    {"label": "Norwegian Krone", "code": "NOK", "symbol": "kr"},
    {"label": "Turkish Lira", "code": "TRY", "symbol": "₺"},
]

SYMBOL_ALIASES = {
    "$": "USD",
    "US$": "USD",
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "A$": "AUD",
    "AU$": "AUD",
    "C$": "CAD",
    "CA$": "CAD",
    "S$": "SGD",
    "NZ$": "NZD",
    "R$": "BRL",
}

DEFAULT_RATES: Dict[str, float] = {
    "USD": 1.0,
    "INR": 83.5,
    "EUR": 0.92,
    "GBP": 0.79,
    "AUD": 1.53,
    "CAD": 1.38,
    "AED": 3.67,
    "SGD": 1.34,
}

_rates_cache: Tuple[float, Dict[str, float]] = (0.0, DEFAULT_RATES.copy())


def get_live_rates() -> Dict[str, float]:
    global _rates_cache
    ts, cached = _rates_cache
    if time.time() - ts < 3600 and cached:
        return cached
    try:
        resp = requests.get("https://api.exchangerate-api.com/v4/latest/USD", timeout=4)
        if resp.ok:
            data = resp.json()
            if isinstance(data.get("rates"), dict):
                _rates_cache = (time.time(), data["rates"])
                return data["rates"]
    except Exception:
        pass
    return cached or DEFAULT_RATES


def get_currency_symbol(code: Optional[str]) -> str:
    if not code:
        return "$"
    trimmed = str(code).strip()
    upper = trimmed.upper()
    mapping = {
        "USD": "$",
        "EUR": "€",
        "GBP": "£",
        "INR": "₹",
        "JPY": "¥",
        "AUD": "A$",
        "CAD": "C$",
        "$": "$",
        "€": "€",
        "£": "£",
        "₹": "₹",
        "¥": "¥",
        "A$": "A$",
        "C$": "C$",
    }
    if upper in mapping:
        return mapping[upper]
    for c in GLOBAL_CURRENCIES:
        if c["code"] == upper or c["symbol"] == trimmed:
            return c["symbol"]
    return trimmed


def resolve_currency_code(curr: Optional[str], fallback_code: str = "USD") -> str:
    if not curr or not str(curr).strip():
        return fallback_code
    trimmed = str(curr).strip()
    upper = trimmed.upper()
    if upper in SYMBOL_ALIASES:
        return SYMBOL_ALIASES[upper]
    for c in GLOBAL_CURRENCIES:
        if c["code"] == upper or c["symbol"].upper() == upper:
            return c["code"]
    return fallback_code


def convert_currency(
    amount: float,
    from_currency: Optional[str],
    to_currency: str = "INR",
    rates: Optional[Dict[str, float]] = None,
    fallback_code: str = "USD",
) -> int:
    if not amount:
        return 0
    rates_map = rates or get_live_rates()
    from_code = resolve_currency_code(from_currency, fallback_code)
    target_code = resolve_currency_code(to_currency, "INR")
    if from_code == target_code:
        return round(amount)
    rate_from = float(rates_map.get(from_code) or (83.5 if from_code == "INR" else 1.0))
    rate_target = float(rates_map.get(target_code) or (83.5 if target_code == "INR" else 1.0))
    return round((amount / rate_from) * rate_target)


def parse_numeric_amount(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if not isinstance(val, str):
        return 0.0
    cleaned = re.sub(r"[^0-9.-]", "", val)
    if not cleaned:
        return 0.0
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def get_invoice_currency_details(revenue_currency: Optional[str]) -> Dict[str, str]:
    raw = (revenue_currency or "USD").strip()
    upper = raw.upper()
    dollar_codes = {"USD", "AUD", "CAD", "NZD", "SGD", "MXN"}

    for c in GLOBAL_CURRENCIES:
        if c["code"] == upper:
            sym = "$" if c["code"] in dollar_codes else c["symbol"]
            return {"code": c["code"], "symbol": sym}

    symbol_mapping = {
        "$": {"code": "USD", "symbol": "$"},
        "€": {"code": "EUR", "symbol": "€"},
        "£": {"code": "GBP", "symbol": "£"},
        "₹": {"code": "INR", "symbol": "₹"},
        "¥": {"code": "JPY", "symbol": "¥"},
        "A$": {"code": "AUD", "symbol": "$"},
        "AU$": {"code": "AUD", "symbol": "$"},
        "C$": {"code": "CAD", "symbol": "$"},
        "CA$": {"code": "CAD", "symbol": "$"},
        "S$": {"code": "SGD", "symbol": "$"},
        "NZ$": {"code": "NZD", "symbol": "$"},
        "R$": {"code": "BRL", "symbol": "R$"},
    }
    if raw in symbol_mapping:
        return symbol_mapping[raw]
    if upper in symbol_mapping:
        return symbol_mapping[upper]

    return {"code": "USD", "symbol": "$"}
