"""Parsing helpers for the messy values found on POs: money and dates."""
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_CURRENCY = re.compile(r"^\s*(?:₹|rs\.?|inr)\s*", re.IGNORECASE)
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")


def parse_money(value) -> Decimal | None:
    """'₹1,24,500.00', 'Rs. 124500', 'INR 1,24,500', '124,500' -> Decimal('124500.00').

    Returns None for empty or unparseable input (the caller decides whether that is an error).
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"), ROUND_HALF_UP)
    if isinstance(value, int):
        return Decimal(value).quantize(Decimal("0.01"))
    if isinstance(value, float):
        # JSON clients may send floats; go through str() so 0.1 stays 0.1
        value = str(value)
    s = _CURRENCY.sub("", str(value)).strip()
    s = s.replace(",", "").replace(" ", "").replace(" ", "")
    if s.endswith("/-"):
        s = s[:-2]
    if not s or not _NUMBER.match(s):
        return None
    try:
        return Decimal(s).quantize(Decimal("0.01"), ROUND_HALF_UP)
    except InvalidOperation:
        return None


def parse_quantity(value) -> Decimal | None:
    if value is None:
        return None
    s = str(value).replace(",", "").strip()
    if not s or not _NUMBER.match(s):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


_DATE_FORMATS = [
    "%Y-%m-%d",  # ISO, also what <input type=date> sends
    "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y",
    "%d-%m-%y", "%d/%m/%y", "%d.%m.%y",
    "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y", "%d %b, %Y", "%b %d, %Y",
]


def parse_date(value) -> date | None:
    """Day-month-year is assumed for ambiguous numeric dates (Indian convention)."""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    s = re.sub(r"\s+", " ", str(value)).strip().rstrip(".")
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s, flags=re.IGNORECASE)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def format_date(d: date | None) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def format_inr(amount: Decimal | None) -> str:
    """Indian digit grouping: 124500 -> ₹1,24,500.00"""
    if amount is None:
        return ""
    sign = "-" if amount < 0 else ""
    amount = abs(amount).quantize(Decimal("0.01"))
    whole, frac = f"{amount:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}₹{whole}.{frac}"


def format_qty(q: Decimal | None) -> str:
    if q is None:
        return ""
    return format(q.normalize(), "f") if q == q.to_integral() else str(q.normalize())
