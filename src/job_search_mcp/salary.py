"""Salary parsing and conversion to USD per month.

Assumptions (also returned by the ``salary_stats`` tool):

* yearly  -> / 12
* monthly -> as is
* weekly  -> x 52 / 12
* daily   -> x 21.67   (260 working days / 12)
* hourly  -> x 173.33  (40 h x 52 weeks / 12, i.e. full-time equivalent)
* Unknown period is inferred from magnitude: < 500 hourly, < 25,000 monthly, otherwise yearly;
  "k"-style text ranges without a period ("$20k - $35k") are read as yearly when >= 15k.
* Non-USD amounts use the static, approximate FX table below (override with the
  ``JOB_SEARCH_FX`` env var, a JSON object like ``{"EUR": 1.1}``). Unknown currencies are skipped.
* After conversion, values outside 200..100,000 USD/month are treated as data errors and skipped.
"""

from __future__ import annotations

import json
import os
import re

HOURS_PER_MONTH = 40 * 52 / 12  # 173.33
DAYS_PER_MONTH = 260 / 12       # 21.67

PERIOD_TO_MONTH = {
    "yearly": 1 / 12,
    "monthly": 1.0,
    "weekly": 52 / 12,
    "daily": DAYS_PER_MONTH,
    "hourly": HOURS_PER_MONTH,
}

# Approximate USD value of one unit of currency. Good enough for ballpark stats, not for payroll.
FX_TO_USD: dict[str, float] = {
    "USD": 1.0, "EUR": 1.08, "GBP": 1.27, "CAD": 0.72, "AUD": 0.65, "NZD": 0.60,
    "CHF": 1.12, "SEK": 0.095, "NOK": 0.093, "DKK": 0.145, "PLN": 0.25, "CZK": 0.043,
    "INR": 0.012, "MXN": 0.055, "BRL": 0.18, "ARS": 0.001, "COP": 0.00025, "ZAR": 0.055,
    "SGD": 0.74, "JPY": 0.0067, "PHP": 0.017, "ILS": 0.27, "AED": 0.27, "UAH": 0.024,
}

MONTHLY_USD_SANE = (200.0, 100_000.0)

_PERIOD_ALIASES = {
    "year": "yearly", "yearly": "yearly", "annual": "yearly", "annually": "yearly", "annum": "yearly", "yr": "yearly",
    "month": "monthly", "monthly": "monthly", "mo": "monthly",
    "week": "weekly", "weekly": "weekly", "wk": "weekly",
    "day": "daily", "daily": "daily",
    "hour": "hourly", "hourly": "hourly", "hr": "hourly", "h": "hourly",
}


def fx_table() -> dict[str, float]:
    table = dict(FX_TO_USD)
    extra = os.environ.get("JOB_SEARCH_FX")
    if extra:
        try:
            table.update({k.upper(): float(v) for k, v in json.loads(extra).items()})
        except (ValueError, AttributeError):
            pass
    return table


def normalize_period(p: str | None) -> str | None:
    if not p:
        return None
    return _PERIOD_ALIASES.get(p.strip().lower().rstrip("s"), _PERIOD_ALIASES.get(p.strip().lower()))


def infer_period(amount: float) -> str:
    if amount < 500:
        return "hourly"
    if amount < 25_000:
        return "monthly"
    return "yearly"


def to_usd_monthly(amount: float | None, currency: str | None, period: str | None) -> float | None:
    """Convert one amount to USD/month. Returns None when it cannot be converted sanely."""
    if amount is None or amount <= 0:
        return None
    cur = (currency or "USD").upper()
    rate = fx_table().get(cur)
    if rate is None:
        return None
    per = normalize_period(period) or infer_period(amount)
    value = amount * PERIOD_TO_MONTH[per] * rate
    lo, hi = MONTHLY_USD_SANE
    if not (lo <= value <= hi):
        return None
    return round(value, 2)


# ---------------------------------------------------------------- free-text salary parsing

_CURRENCY_HINTS = [
    (re.compile(r"US\$|\bUSD\b"), "USD"), (re.compile(r"CA\$|C\$|\bCAD\b"), "CAD"),
    (re.compile(r"A\$|\bAUD\b"), "AUD"), (re.compile(r"€|\bEUR\b"), "EUR"),
    (re.compile(r"£|\bGBP\b"), "GBP"), (re.compile(r"₹|\bINR\b"), "INR"),
    (re.compile(r"\bCHF\b"), "CHF"), (re.compile(r"\bPLN\b|zł"), "PLN"),
    (re.compile(r"\$"), "USD"),
]
_PERIOD_RE = re.compile(
    r"(?:/|\bper\b|\ba\b|\bp\.?\s?)\s*(hour|hr|h|month|mo|year|yr|annum|week|wk|day)\b|\b(hourly|monthly|yearly|annual(?:ly)?|weekly|daily)\b",
    re.I,
)
_NUM_RE = re.compile(r"(\d{1,3}(?:[ ,.]\d{3})+|\d+(?:[.,]\d{1,2})?)\s*([kKmM])?(?![\d])")


def _to_number(token: str, suffix: str | None) -> float:
    t = token.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:[,.]\d{3})+", t):        # 100,000 / 100.000 -> thousands separators
        t = re.sub(r"[,.]", "", t)
    else:                                                 # 35,3 / 3.5 -> decimal separator
        t = t.replace(",", ".")
    n = float(t)
    if suffix:
        n *= 1_000 if suffix.lower() == "k" else 1_000_000
    return n


def parse_salary_text(text: str | None) -> dict | None:
    """Parse strings like '$20k -$35k', '$3.5k–$5k/month', '€60,000 - 70,000 per year', '$14/hour'.

    Returns {"min", "max", "currency", "period"} or None when no amount is found.
    """
    if not text or not text.strip():
        return None
    s = text.replace("–", "-").replace("—", "-")
    matches = list(_NUM_RE.finditer(s))
    if not matches:
        return None
    suffixes = [m.group(2) for m in matches]
    # "$50-75k": a trailing k/M applies to bare small numbers in the same range
    last_suffix = next((x for x in reversed(suffixes) if x), None)
    nums = []
    for m in matches:
        suf = m.group(2)
        if not suf and last_suffix and float(m.group(1).replace(",", ".").replace(" ", "")) < 1000 \
                and not re.fullmatch(r"\d{1,3}(?:[ ,.]\d{3})+", m.group(1)):
            suf = last_suffix
        nums.append(_to_number(m.group(1), suf))
    nums = [n for n in nums if n > 0][:2]
    if not nums:
        return None
    currency = None
    for rx, code in _CURRENCY_HINTS:
        if rx.search(s):
            currency = code
            break
    pm = _PERIOD_RE.search(s)
    period = normalize_period(next(g for g in pm.groups() if g)) if pm else None
    lo, hi = min(nums), max(nums)
    if period is None:
        # "$20k - $35k" with no period is a yearly figure in practice; plain numbers use magnitude.
        period = ("yearly" if lo >= 15_000 else "monthly") if last_suffix else infer_period(lo)
    return {"min": lo, "max": hi, "currency": currency or "USD", "period": period}


def median(values: list[float]) -> float | None:
    if not values:
        return None
    v = sorted(values)
    n = len(v)
    mid = n // 2
    return v[mid] if n % 2 else (v[mid - 1] + v[mid]) / 2
