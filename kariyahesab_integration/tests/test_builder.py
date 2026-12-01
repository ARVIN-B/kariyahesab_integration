"""Builder tests with a minimal `frappe` stub (no bench needed).

Validates the risky logic: subject detection, settlement, reference-data resolver
fallbacks, and pattern routing (sale / gold / export / waybill).
"""

import sys
import types


# --- install a minimal frappe stub BEFORE importing the builder ---------------
def _install_frappe_stub(get_value_map=None):
    frappe = types.ModuleType("frappe")
    frappe._ = lambda s, *a, **k: s

    def throw(msg, *a, **k):
        raise ValueError(msg)

    frappe.throw = throw

    db = types.SimpleNamespace()
    _map = get_value_map or {}

    def get_value(doctype, name, field, as_dict=False):
        val = _map.get((doctype, name))
        if as_dict:
            return val or {}
        if isinstance(val, dict) and isinstance(field, str):
            return val.get(field)
        return val

    db.get_value = get_value
    frappe.db = db
    sys.modules["frappe"] = frappe
    # `from frappe import _` also needs the submodule attribute resolvable.
    return frappe


# Install the stub ONLY when a real (or fuller) frappe isn't already loaded.
# Inside `bench run-tests` the real module is live — replacing it in sys.modules
# would poison every later `import frappe` in the process (e.g. cache_manager
# during test cleanup). A bare placeholder from a sibling test file (no `db`)
# is fine to upgrade.
if not hasattr(sys.modules.get("frappe"), "db"):
    _install_frappe_stub()

from kariyahesab_integration.sync import builder  # noqa: E402


class Obj(dict):
    """dict that also supports attribute access (mimics a Frappe doc/row)."""

    def __getattr__(self, k):
        return self.get(k)

    def __setattr__(self, k, v):
        self[k] = v


def _settings(**over):
    base = dict(default_invoice_type=1, default_invoice_pattern=1, default_sale_type=1,
                default_unit_type_code=1627, default_money_type=364)
    base.update(over)
    return Obj(base)


def _item(**over):
    base = dict(item_code="IT1", item_name="Item 1", qty=2, rate=1000, discount_amount=0,
                uom="Nos", kariya_kalacode="C1")
    base.update(over)
    return Obj(base)


def _invoice(**over):
    base = dict(name="SINV-001", docstatus=1, posting_date="2025-04-22", posting_time="10:00:00",
                customer="CUST", currency="IRR", conversion_rate=1, grand_total=2000,
                outstanding_amount=0, remarks="x", is_return=0, amended_from=None,
                items=[_item()])
    base.update(over)
    return Obj(base)


def test_subject_detection():
    assert builder.determine_subject(_invoice()) == builder.SUBJECT_ORIGINAL
    assert builder.determine_subject(_invoice(is_return=1)) == builder.SUBJECT_RETURN
    # An amendment whose original never got a tax serial is a fresh registration...
    assert builder.determine_subject(_invoice(amended_from="SINV-000")) == builder.SUBJECT_ORIGINAL
    # ...and only becomes a correction when the original is registered in Modian.
    original_get_value = builder.frappe.db.get_value
    builder.frappe.db.get_value = lambda dt, name, field, **kw: (
        "A" * 22 if (dt, name, field) == ("Sales Invoice", "SINV-000", "kariya_factornum")
        else original_get_value(dt, name, field, **kw))
    try:
        assert builder.determine_subject(_invoice(amended_from="SINV-000")) == builder.SUBJECT_CORRECTION
    finally:
        builder.frappe.db.get_value = original_get_value


def test_unique_id_is_deterministic():
    a = builder.unique_id_for(_invoice())
    b = builder.unique_id_for(_invoice())
    assert a == b and len(a) == 36


def test_void_unique_id_differs_from_registration():
    inv = _invoice(kariya_factornum="A" * 22)
    assert builder.build_revoke_payload(inv)["uniqueId"] != builder.unique_id_for(inv)


def test_iso_date_has_no_utc_marker():
    # A trailing Z would let the server shift the fiscal date by the Iran offset.
    assert builder._to_iso("2025-04-22", "10:00:00") == "2025-04-22T10:00:00"
    assert builder._to_iso("2025-04-22") == "2025-04-22T00:00:00"


def test_unit_type_fallback_to_settings():
    # No item code mapping, get_value returns None -> settings default.
    assert builder.resolve_unit_type(_item(kariya_unit_type=None), _settings()) == 1627
    # Explicit on item wins.
    assert builder.resolve_unit_type(_item(kariya_unit_type=164), _settings()) == 164


def test_sale_payload_cash():
    subject, p = builder.build_payload(_invoice(), _settings())
    assert subject == builder.SUBJECT_ORIGINAL
    assert p["invoicePattern"] == 1 and p["invoiceType"] == 1
    assert p["paymentType"] == builder.PT_CASH
    assert p["invoiceItems"][0]["unitPrice"] == 1000
    assert p["invoiceItems"][0]["moneyType"] == 364
    assert "stuffIRRValue" not in p["invoiceItems"][0]


def test_credit_and_mixed_settlement():
    _, credit = builder.build_payload(_invoice(outstanding_amount=2000), _settings())
    assert credit["paymentType"] == builder.PT_CREDIT
    _, mixed = builder.build_payload(_invoice(outstanding_amount=500), _settings())
    assert mixed["paymentType"] == builder.PT_MIXED
    assert mixed["cashPaymentAmount"] == 1500 and mixed["creditPaymentAmount"] == 500


def test_settlement_excludes_vat():
    # Items net 2000, grand total 2200 (200 VAT): cash+credit must tie to the
    # ex-VAT base per the spec (cap = Σ((fee×am)−dis); Cr = Xs − W − W2 − C).
    _, cash = builder.build_payload(_invoice(grand_total=2200), _settings())
    assert cash["cashPaymentAmount"] == 2000 and cash["creditPaymentAmount"] == 0
    _, mixed = builder.build_payload(_invoice(grand_total=2200, outstanding_amount=1100),
                                     _settings())
    assert mixed["cashPaymentAmount"] + mixed["creditPaymentAmount"] == 2000
    assert mixed["cashPaymentAmount"] == 1000  # half paid -> half of the base


def test_line_discount_is_total_not_per_unit():
    inv = _invoice(items=[_item(qty=4, rate=1000, discount_amount=50)])
    _, p = builder.build_payload(inv, _settings())
    assert p["invoiceItems"][0]["discount"] == 200  # 4 × 50, whole rial


def test_export_pattern_uses_rial_value_not_unit_price():
    inv = _invoice(items=[_item(kariya_stuff_irr_value=5000, kariya_stuff_currency_value=10,
                                kariya_net_weight=3)])
    _, p = builder.build_payload(inv, _settings(default_invoice_pattern=7))
    line = p["invoiceItems"][0]
    assert line["stuffIRRValue"] == 5000 and line["stuffCurrencyValue"] == 10
    assert "unitPrice" not in line
    assert "customsDeclarationCottageNumber" in p


def test_gold_pattern_adds_gold_fields():
    inv = _invoice(items=[_item(kariya_construction_wages=10, kariya_sale_profit=20,
                                kariya_broker_commission=5, kariya_cutie="750")])
    _, p = builder.build_payload(inv, _settings(default_invoice_pattern=3))
    line = p["invoiceItems"][0]
    assert line["constructionWages"] == 10 and line["cutie"] == "750"


def test_waybill_pattern_header_and_shipped_goods():
    inv = _invoice(kariya_lading_number="LAD1", kariya_lading_type="1",
                   kariya_total_net_weight=100)
    _, p = builder.build_payload(inv, _settings(default_invoice_pattern=8))
    assert p["ladingNumber"] == "LAD1" and p["ladingType"] == 1
    assert isinstance(p["invoiceShippedGoods"], list) and p["invoiceShippedGoods"]
    assert p["invoiceItems"][0]["moneyISOCode"] == "IRR"


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))
