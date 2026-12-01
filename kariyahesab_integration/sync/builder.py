"""Build Kisan / mizeOnline invoice payloads from an ERPNext Sales Invoice.

Produces the v6 body documented in ../../KISAN_API.md §3/§5/§7 (camelCase, with
`invoiceItems`/`invoicePayments`, and `invoiceShippedGoods` for waybills). One Sales
Invoice -> one invoice dict; the client wraps it in a one-element array.

Reference-data resolution (unit type, money type, country/city codes) reads the mapping
fields seeded onto native masters, falling back to Settings defaults.
"""

from __future__ import annotations

import uuid

import frappe
from frappe import _

_UNIQUE_NS = uuid.UUID("6b7f0c1e-0000-5000-8000-6b6172697961")

DEFAULT_MONEY_TYPE = 364   # Rial (moneytype sheet)
DEFAULT_UNIT_TYPE = 1627   # each / عدد (unittype sheet)

# invoiceSubject (List 6)
SUBJECT_ORIGINAL, SUBJECT_CORRECTION, SUBJECT_VOID, SUBJECT_RETURN = 1, 2, 3, 4
# settlement / paymentType (List 3)
PT_CASH, PT_CREDIT, PT_MIXED = 1, 2, 3
# patterns (List 5)
PATTERN_GOLD, PATTERN_EXPORT, PATTERN_WAYBILL = 3, 7, 8


def unique_id_for(invoice) -> str:
    if invoice.get("kariya_unique_id"):
        return invoice.get("kariya_unique_id")
    return str(uuid.uuid5(_UNIQUE_NS, invoice.name))


def determine_subject(invoice) -> int:
    if getattr(invoice, "is_return", 0):
        return SUBJECT_RETURN
    if getattr(invoice, "amended_from", None):
        # A corrective invoice (اصلاحی) only exists relative to an invoice that
        # actually reached Modian. If the original was never registered, this
        # amendment is simply a fresh registration.
        if frappe.db.get_value("Sales Invoice", invoice.amended_from, "kariya_factornum"):
            return SUBJECT_CORRECTION
    return SUBJECT_ORIGINAL


def _pattern(invoice, settings) -> int:
    return int(invoice.get("kariya_invoice_pattern") or settings.default_invoice_pattern or 1)


def validate_invoice(invoice, settings):
    if invoice.docstatus != 1:
        frappe.throw(_("Only submitted invoices can be sent to KariyaHesab."))

    invoice_type = int(invoice.get("kariya_invoice_type") or settings.default_invoice_type or 1)
    if invoice_type == 1 and not _get_meli(invoice):
        frappe.throw(_("Buyer national/economic code (meli) is required for a Type-1 invoice."))

    pattern = _pattern(invoice, settings)
    for item in invoice.get("items") or []:
        # Waybill lines may legitimately lack a commodity code (goods listed separately).
        if pattern != PATTERN_WAYBILL and not _commodity_code(item):
            frappe.throw(_("Item {0} is missing a KariyaHesab commodity code.").format(item.item_code))

    if pattern == PATTERN_WAYBILL and not invoice.get("kariya_lading_number"):
        frappe.throw(_("Waybill pattern requires a Lading Number on the invoice."))


def build_payload(invoice, settings) -> tuple[int, dict]:
    subject = determine_subject(invoice)
    invoice_type = int(invoice.get("kariya_invoice_type") or settings.default_invoice_type or 1)
    pattern = _pattern(invoice, settings)
    sale_type = int(settings.default_sale_type or 1)
    money_type = resolve_money_type(invoice, settings)
    equivalent_to_rial = _equivalent_to_rial(invoice)

    payload = {
        "invoiceNumber": invoice.name,
        "uniqueId": unique_id_for(invoice),
        "invoiceDate": _to_iso(invoice.posting_date, invoice.get("posting_time")),
        "invoiceType": invoice_type,
        "invoicePattern": pattern,
        "invoiceSubject": subject,
        "saleType": sale_type,
        "description": (invoice.remarks or "")[:255],
        "isUpdate": False,
    }

    if subject in (SUBJECT_CORRECTION, SUBJECT_RETURN, SUBJECT_VOID):
        payload["referenceTaxSerialNumber"] = _reference_tax_serial(invoice)

    _add_buyer(payload, invoice, invoice_type)
    _add_settlement(payload, invoice)

    if pattern == PATTERN_EXPORT:
        _add_export_header(payload, invoice)
    if pattern == PATTERN_WAYBILL:
        _add_waybill_header(payload, invoice)
        payload["invoiceShippedGoods"] = _build_shipped_goods(invoice)

    payload["invoiceItems"] = [
        _build_item(it, settings, pattern, money_type, equivalent_to_rial)
        for it in (invoice.get("items") or [])
    ]
    payload["invoicePayments"] = _build_payments(invoice, settings)
    return subject, payload


def build_revoke_payload(invoice) -> dict:
    # The void is a NEW registration (it gets its own tax serial), so it must
    # carry its own uniqueId — reusing the original's would collide as duplicate.
    return {
        "uniqueId": str(uuid.uuid5(_UNIQUE_NS, f"{invoice.name}::void")),
        "invoiceNumber": invoice.name,
        "invoiceDate": _to_iso(invoice.posting_date, invoice.get("posting_time")),
        "referenceTaxSerialNumber": invoice.get("kariya_factornum") or _reference_tax_serial(invoice),
        "description": "Void via ERPNext",
    }


def build_commodity_payload(item, settings) -> dict:
    """One row for /taxpayer/api/CommodityServiceExternalService (goods registration)."""
    return {
        "stuffCode": item.get("kariya_stuff_id") or "",
        "commodityCode": item.get("kariya_kalacode") or item.get("item_code") or item.get("name"),
        "stuffTitle": item.get("item_name") or item.get("item_code") or item.get("name"),
        "title": item.get("item_name") or item.get("item_code") or item.get("name"),
        "defaultTaxPercent": item.get("kariya_tax_percent") or 0,
        "defaultBaseUnitTypeCode": _int_or_none(item.get("kariya_unit_type"))
        or int(settings.default_unit_type_code or DEFAULT_UNIT_TYPE),
    }


# ---------------------------------------------------------------------------
# reference-data resolvers
# ---------------------------------------------------------------------------
def resolve_money_type(invoice, settings) -> int:
    if invoice.currency:
        code = frappe.db.get_value("Currency", invoice.currency, "kariya_money_type")
        if code:
            return int(code)
    return int(settings.default_money_type or DEFAULT_MONEY_TYPE)


def resolve_unit_type(item, settings) -> int:
    if item.get("kariya_unit_type"):
        return int(item.get("kariya_unit_type"))
    if item.get("uom"):
        code = frappe.db.get_value("UOM", item.get("uom"), "kariya_unit_type")
        if code:
            return int(code)
    return int(settings.default_unit_type_code or DEFAULT_UNIT_TYPE)


def _equivalent_to_rial(invoice) -> float:
    # Rial value of 1 currency unit. For base-currency invoices this is 1.
    rate = invoice.get("conversion_rate") or 1
    try:
        return float(rate) or 1
    except (ValueError, TypeError):
        return 1


def _country_code(country_name):
    if not country_name:
        return None
    return frappe.db.get_value("Country", country_name, "kariya_country_code")


# ---------------------------------------------------------------------------
# header builders
# ---------------------------------------------------------------------------
def _add_buyer(payload, invoice, invoice_type):
    buyer = {}
    if invoice.customer:
        buyer = frappe.db.get_value(
            "Customer", invoice.customer,
            ["kariya_buyer_type", "kariya_meli", "kariya_economic_code",
             "kariya_postal_code", "customer_name"],
            as_dict=True,
        ) or {}
    payload.update({
        "buyerType": int(buyer.get("kariya_buyer_type") or 1),
        "buyerNationalCode": _get_meli(invoice) or "",
        "buyerEconomicCode": buyer.get("kariya_economic_code") or "",
        "buyerPostalCode": buyer.get("kariya_postal_code") or "",
        "buyerCompanyName": buyer.get("customer_name") or "",
    })


def _add_settlement(payload, invoice):
    """Settlement split per the spec: cash + credit tie to the after-discount total
    EXCLUDING VAT/duties (cap = Σ((fee×am)−dis); Cr = Xs − W − W2 − C), in rial."""
    grand_total = abs(invoice.grand_total or invoice.rounded_total or 0)
    outstanding = abs(invoice.outstanding_amount or 0)
    paid = max(grand_total - outstanding, 0)
    net_base = _net_base_rial(invoice)
    if outstanding <= 0:
        payload.update({"paymentType": PT_CASH, "cashPaymentAmount": net_base, "creditPaymentAmount": 0})
    elif paid <= 0:
        payload.update({"paymentType": PT_CREDIT, "cashPaymentAmount": 0, "creditPaymentAmount": net_base})
    else:
        # Split the ex-VAT base in the same proportion as the actual cash received.
        cash = round(net_base * (paid / grand_total)) if grand_total else 0
        payload.update({"paymentType": PT_MIXED, "cashPaymentAmount": cash,
                        "creditPaymentAmount": net_base - cash})


def _net_base_rial(invoice) -> float:
    """Σ((unit price × qty) − line discount) over the items, in rial equivalent."""
    rate = _equivalent_to_rial(invoice)
    total = 0.0
    for item in (invoice.get("items") or []):
        line = (item.rate or 0) * abs(item.qty or 0) - _line_discount(item)
        total += line * rate
    return round(total, 2)


def _line_discount(item) -> float:
    """Total line discount in transaction currency (ERPNext stores it per unit)."""
    return abs(getattr(item, "discount_amount", 0) or 0) * abs(item.qty or 0)


def _add_export_header(payload, invoice):
    payload.update({
        "sellerCustomsLicenseNumber": invoice.get("kariya_seller_customs_license") or "",
        "sellerCustomsDeclarationNumber": invoice.get("kariya_seller_customs_decl") or "",
        "customsDeclarationCottageNumber": invoice.get("kariya_cottage_number") or "",
        "customsDeclarationCottageDate": _to_iso(invoice.get("kariya_cottage_date"))
        if invoice.get("kariya_cottage_date") else None,
    })


def _add_waybill_header(payload, invoice):
    payload.update({
        "ladingNumber": invoice.get("kariya_lading_number"),
        "ladingType": _int_or_none(invoice.get("kariya_lading_type")),
        "totalNetWeight": invoice.get("kariya_total_net_weight") or 0,
        "carrierNumber": invoice.get("kariya_carrier_number") or "",
        "transmitterNationalCode": invoice.get("kariya_transmitter_code") or "",
        "receiverNationalCode": invoice.get("kariya_receiver_code") or "",
        "driverNationalCode": invoice.get("kariya_driver_code") or "",
        "originCountryCode": _country_code(invoice.get("kariya_origin_country")),
        "originCityCode": invoice.get("kariya_origin_city") or None,
        "destinationCountryCode": _country_code(invoice.get("kariya_dest_country")),
        "destinationCityCode": invoice.get("kariya_dest_city") or None,
        "referenceLadingNumber": invoice.get("kariya_ref_lading_number") or None,
    })


# ---------------------------------------------------------------------------
# item / payment / shipped-goods builders
# ---------------------------------------------------------------------------
def _build_item(item, settings, pattern, money_type, equivalent_to_rial) -> dict:
    row = {
        "commodityCode": _commodity_code(item),
        # The API spells this lowercase in every sample; discount is the TOTAL
        # line discount in whole rial (the service accepts no decimals).
        "stuffid": item.get("kariya_stuff_id") or None,
        "amount": abs(item.qty or 0),
        "unitType": resolve_unit_type(item, settings),
        "moneyType": money_type,
        "equivalentToRial": equivalent_to_rial,
        "discount": round(_line_discount(item) * equivalent_to_rial),
        "taxPercent": _tax_percent(item),
    }

    if pattern == PATTERN_EXPORT:
        # Export: send Rial value instead of unit price.
        row["stuffIRRValue"] = item.get("kariya_stuff_irr_value") or (item.rate or 0) * abs(item.qty or 0)
        row["stuffCurrencyValue"] = item.get("kariya_stuff_currency_value") or 0
        row["netWeight"] = item.get("kariya_net_weight") or 0
    else:
        row["unitPrice"] = item.rate or 0

    if pattern == PATTERN_GOLD:
        row.update({
            "constructionWages": item.get("kariya_construction_wages") or 0,
            "saleProfit": item.get("kariya_sale_profit") or 0,
            "brokerCommission": item.get("kariya_broker_commission") or 0,
            "cutie": item.get("kariya_cutie") or None,
        })

    if pattern == PATTERN_WAYBILL:
        # Lading lines identify goods by stuffid only (official sample sends
        # commodityCode: null) — no commodity pre-registration for this pattern.
        row["commodityCode"] = None
        row["moneyISOCode"] = "IRR"
        row["stuffTitle"] = item.get("item_name") or None

    return row


def _build_shipped_goods(invoice) -> list:
    goods = []
    for item in (invoice.get("items") or []):
        goods.append({
            "stuffTitle": item.get("item_name") or item.item_code,
            "stuffid": item.get("kariya_stuff_id") or None,
            "description": item.get("description") or None,
        })
    return goods


def _build_payments(invoice, settings) -> list:
    # The payment row mirrors cashPaymentAmount (after-discount, ex-VAT, rial).
    grand_total = abs(invoice.grand_total or 0)
    outstanding = abs(invoice.outstanding_amount or 0)
    paid = max(grand_total - outstanding, 0)
    if paid <= 0:
        return []
    net_base = _net_base_rial(invoice)
    cash = round(net_base * (paid / grand_total)) if grand_total else 0
    return [{
        "paymentMethod": int(getattr(settings, "default_payment_method", None) or 5),
        "paymentAmount": cash,
        "paymentDate": _to_iso(invoice.posting_date, invoice.get("posting_time")),
    }]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _reference_tax_serial(invoice):
    ref = invoice.get("return_against") or invoice.get("amended_from")
    if ref:
        return frappe.db.get_value("Sales Invoice", ref, "kariya_factornum")
    return None


def _commodity_code(item):
    return item.get("kariya_kalacode") or item.item_code


def _tax_percent(item):
    if item.get("kariya_tax_percent") is not None:
        return item.get("kariya_tax_percent")
    return getattr(item, "tax_rate", 0) or 0


def _get_meli(invoice):
    if invoice.get("kariya_meli"):
        return invoice.get("kariya_meli")
    if invoice.customer:
        return frappe.db.get_value("Customer", invoice.customer, "kariya_meli")
    return None


def _to_iso(posting_date, posting_time=None):
    # Local ISO-8601 without a zone marker, matching the official samples.
    # A trailing "Z" would claim UTC and could shift the fiscal date by the
    # Iran offset when the server normalizes it.
    date_str = str(posting_date)[:10]
    time_str = str(posting_time)[:8] if posting_time else "00:00:00"
    return f"{date_str}T{time_str}"


def _int_or_none(v):
    try:
        return int(v) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None
