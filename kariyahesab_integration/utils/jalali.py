"""Gregorian -> Shamsi (Jalali) date conversion.

KariyaHesab expects dates as `YYYY/MM/DD` in the Jalali calendar (e.g. 1403/08/15).
ERPNext stores Gregorian dates. We convert with `jdatetime` (pure-python).
"""

from __future__ import annotations

import datetime

import jdatetime


def to_shamsi(value) -> str:
    """Convert a Gregorian date/datetime/ISO-string to a Shamsi 'YYYY/MM/DD' string.

    Accepts datetime.date, datetime.datetime, or 'YYYY-MM-DD' strings (Frappe's format).
    """
    g = _coerce_to_date(value)
    j = jdatetime.date.fromgregorian(date=g)
    return f"{j.year:04d}/{j.month:02d}/{j.day:02d}"


def _coerce_to_date(value) -> datetime.date:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        # Frappe stores dates as 'YYYY-MM-DD' (and datetimes with a trailing time).
        return datetime.date.fromisoformat(value[:10])
    raise TypeError(f"Unsupported date value for Shamsi conversion: {value!r}")
