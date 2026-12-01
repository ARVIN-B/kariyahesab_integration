"""Tests for the accounting preflight controls (no Frappe needed)."""

import types


class Obj(dict):
    def __getattr__(self, k):
        return self.get(k)


def _import_controls():
    # controls imports nothing from frappe at module load, but be safe.
    import sys
    if "frappe" not in sys.modules:
        sys.modules["frappe"] = types.ModuleType("frappe")
    from kariyahesab_integration.sync import controls
    return controls


controls = _import_controls()


def _invoice(grand_total=2000):
    return Obj(grand_total=grand_total, rounded_total=grand_total)


def _good_payload(**over):
    p = {
        "invoiceNumber": "SINV-1", "uniqueId": "u", "invoiceDate": "2025-04-22T00:00:00.000Z",
        "invoiceType": 1, "invoicePattern": 1, "invoiceSubject": 1,
        "buyerNationalCode": "0000000000",
        "paymentType": 1, "cashPaymentAmount": 2000, "creditPaymentAmount": 0,
        "invoiceItems": [
            {"amount": 2, "unitPrice": 1000, "unitType": 1627, "moneyType": 364,
             "commodityCode": "C1", "taxPercent": 9},
        ],
    }
    p.update(over)
    return p


def test_clean_invoice_passes():
    errors, warnings = controls.run(_invoice(), _good_payload())
    assert errors == []


def test_missing_buyer_id_blocks_type1():
    errors, _ = controls.run(_invoice(), _good_payload(buyerNationalCode=""))
    assert any(e["code"] == "NO_BUYER_ID" for e in errors)


def test_type2_without_buyer_is_ok():
    errors, _ = controls.run(_invoice(), _good_payload(invoiceType=2, buyerNationalCode=""))
    assert not any(e["code"] == "NO_BUYER_ID" for e in errors)


def test_settlement_mismatch_blocks():
    errors, _ = controls.run(_invoice(), _good_payload(cashPaymentAmount=1500))
    assert any(e["code"] == "SETTLEMENT_MISMATCH" for e in errors)


def test_correction_requires_reference():
    errors, _ = controls.run(_invoice(), _good_payload(invoiceSubject=2))
    assert any(e["code"] == "NO_REFERENCE" for e in errors)
    errors2, _ = controls.run(_invoice(), _good_payload(invoiceSubject=2,
                                                        referenceTaxSerialNumber="A123"))
    assert not any(e["code"] == "NO_REFERENCE" for e in errors2)


def test_line_price_and_qty_and_unit():
    errors, _ = controls.run(_invoice(), _good_payload(invoiceItems=[
        {"amount": 0, "unitPrice": 0, "unitType": None, "moneyType": 364, "commodityCode": "C"}
    ]))
    codes = {e["code"] for e in errors}
    assert {"LINE_QTY", "LINE_PRICE", "LINE_UNIT"} <= codes


def test_export_line_needs_irr_value_not_unit_price():
    errors, _ = controls.run(_invoice(), _good_payload(invoicePattern=7, invoiceItems=[
        {"amount": 1, "stuffIRRValue": 0, "unitType": 1627, "moneyType": 364, "commodityCode": "C"}
    ]))
    assert any(e["code"] == "LINE_IRR_VALUE" for e in errors)


def test_zero_total_blocks():
    errors, _ = controls.run(_invoice(grand_total=0), _good_payload(cashPaymentAmount=0))
    assert any(e["code"] == "ZERO_TOTAL" for e in errors)


if __name__ == "__main__":
    import pytest, sys
    sys.exit(pytest.main([__file__, "-q"]))
