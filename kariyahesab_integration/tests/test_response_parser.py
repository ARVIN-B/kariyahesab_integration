"""Tests for the swappable response-parser layer (Kisan / mizeOnline contract)."""

import json

import pytest

from kariyahesab_integration.client import response_parser
from kariyahesab_integration.client.exceptions import PermanentError, TransientError


def _envelope(error=False, status=None, **row):
    data = []
    if status is not None or row:
        data = [{"status": status, **row}]
    return json.dumps({"error": error, "message": None, "data": data})


def test_success_status_3():
    r = response_parser.parse(200, _envelope(status=3, taxSerialNumber="A000000000000000000001"))
    assert r.success is True
    assert r.invoice_number == "A000000000000000000001"
    assert r.status_code == 3


def test_invalid_commodity_status_1_is_permanent():
    body = _envelope(status=1, description="کد کالا نامعتبر است", title="CommodityCode")
    r = response_parser.parse(200, body)
    assert r.success is False
    assert r.transient is False
    assert r.status_code == 1
    assert r.error_field == "CommodityCode"
    with pytest.raises(PermanentError):
        response_parser.raise_for_result(r)


def test_duplicate_status_2_is_permanent():
    r = response_parser.parse(200, _envelope(status=2, description="duplicate", title="InvoiceNumber"))
    assert r.success is False
    assert r.transient is False
    assert r.status_code == 2


def test_envelope_error_true_is_permanent():
    r = response_parser.parse(200, json.dumps({"error": True, "message": "boom", "data": []}))
    assert r.success is False
    assert r.transient is False
    assert r.error_message == "boom"


def test_5xx_is_transient():
    r = response_parser.parse(503, "service unavailable")
    assert r.success is False
    assert r.transient is True
    with pytest.raises(TransientError):
        response_parser.raise_for_result(r)


def test_no_response_is_transient():
    r = response_parser.parse(None, "")
    assert r.success is False
    assert r.transient is True


def test_4xx_is_permanent():
    r = response_parser.parse(401, json.dumps({"message": "unauthorized"}))
    assert r.success is False
    assert r.transient is False
    assert r.error_message == "unauthorized"


def test_summary_strings():
    assert "OK" in response_parser.parse(200, _envelope(status=3, taxSerialNumber="A1")).summary()
    assert "FAIL/transient" in response_parser.parse(500, "boom").summary()
    assert "FAIL/permanent" in response_parser.parse(200, _envelope(status=1, title="X")).summary()


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-q"]))
