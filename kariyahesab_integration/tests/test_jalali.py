"""Standalone tests for Gregorian->Shamsi conversion (no Frappe needed)."""

import datetime

from kariyahesab_integration.utils.jalali import to_shamsi


def test_known_date():
    # 2024-11-05 Gregorian == 1403/08/15 Shamsi
    assert to_shamsi(datetime.date(2024, 11, 5)) == "1403/08/15"


def test_accepts_iso_string():
    assert to_shamsi("2024-11-05") == "1403/08/15"


def test_accepts_datetime():
    assert to_shamsi(datetime.datetime(2024, 11, 5, 13, 30)) == "1403/08/15"


def test_nowruz_boundary():
    # 2025-03-21 is 1 Farvardin 1404 (Persian new year)
    assert to_shamsi(datetime.date(2025, 3, 21)) == "1404/01/01"
    # day before is the last day of 1403
    assert to_shamsi(datetime.date(2025, 3, 20)) == "1403/12/30"


if __name__ == "__main__":
    test_known_date()
    test_accepts_iso_string()
    test_accepts_datetime()
    test_nowruz_boundary()
    print("jalali tests passed")
