"""Accounting controls — preflight checks run on the built payload BEFORE it is sent.

These are the "would an accountant sign off on this?" gates: required fiscal fields,
settlement tie-out, and per-line sanity. They run against the *payload* (so they validate
exactly what will hit Modian) plus the source invoice for the money totals.

`run(invoice, payload)` returns (errors, warnings) — lists of {code, message}. The engine
blocks the send when there are any errors; warnings are surfaced but don't block.
"""

from __future__ import annotations

# Rounding tolerance for the settlement tie-out (Rial).
TIE_OUT_TOLERANCE = 1.0

# Patterns where a per-line commodity code is not required (goods listed separately).
_PATTERN_WAYBILL = 8
_PATTERN_EXPORT = 7


def run(invoice, payload) -> tuple[list, list]:
    errors, warnings = [], []

    def err(code, msg):
        errors.append({"code": code, "message": msg})

    def warn(code, msg):
        warnings.append({"code": code, "message": msg})

    pattern = int(payload.get("invoicePattern") or 0)
    subject = int(payload.get("invoiceSubject") or 1)
    invoice_type = int(payload.get("invoiceType") or 1)

    # --- header-level fiscal requirements -----------------------------------
    if not payload.get("invoiceNumber"):
        err("NO_INVOICE_NUMBER", "Invoice number is missing.")
    if not payload.get("uniqueId"):
        err("NO_UNIQUE_ID", "uniqueId is missing.")
    if not payload.get("invoiceDate"):
        err("NO_DATE", "Invoice date is missing.")

    if invoice_type == 1 and not payload.get("buyerNationalCode"):
        err("NO_BUYER_ID", "Type-1 invoice requires the buyer national/economic code (meli).")

    if subject in (2, 3, 4) and not payload.get("referenceTaxSerialNumber"):
        err("NO_REFERENCE", "Correction/void/return requires referenceTaxSerialNumber "
                            "(the original invoice's tax serial number).")

    # --- monetary totals & settlement tie-out -------------------------------
    grand_total = abs(_num(invoice.grand_total) or _num(invoice.rounded_total))
    if grand_total <= 0:
        err("ZERO_TOTAL", "Invoice grand total must be greater than zero.")

    # Per the spec, cash + credit must equal the after-discount total EXCLUDING
    # VAT/duties: cap = Σ((fee × am) − dis); Cr = Xs − W − W2 − C.
    base = _settlement_base(payload)
    cash = _num(payload.get("cashPaymentAmount"))
    credit = _num(payload.get("creditPaymentAmount"))
    ptype = int(payload.get("paymentType") or 0)
    if base > 0:
        if abs((cash + credit) - base) > TIE_OUT_TOLERANCE:
            err("SETTLEMENT_MISMATCH",
                f"Cash ({cash}) + credit ({credit}) = {cash + credit} does not match the "
                f"after-discount ex-VAT base ({base}).")
        if ptype == 1 and abs(cash - base) > TIE_OUT_TOLERANCE:
            warn("CASH_NOT_FULL", "Cash settlement but cash amount != after-discount base.")
        if ptype == 2 and abs(credit - base) > TIE_OUT_TOLERANCE:
            warn("CREDIT_NOT_FULL", "Credit settlement but credit amount != after-discount base.")

    # --- line items ----------------------------------------------------------
    items = payload.get("invoiceItems") or []
    if not items:
        err("NO_ITEMS", "Invoice has no line items.")

    for i, line in enumerate(items, start=1):
        if _num(line.get("amount")) <= 0:
            err("LINE_QTY", f"Line {i}: quantity (amount) must be greater than zero.")
        if pattern == _PATTERN_EXPORT:
            if _num(line.get("stuffIRRValue")) <= 0:
                err("LINE_IRR_VALUE", f"Line {i}: export line requires stuffIRRValue > 0.")
        elif _num(line.get("unitPrice")) <= 0:
            err("LINE_PRICE", f"Line {i}: unit price must be greater than zero.")
        if not line.get("unitType"):
            err("LINE_UNIT", f"Line {i}: unit type is not set (map the item/UOM, or set a default).")
        if not line.get("moneyType"):
            err("LINE_MONEY", f"Line {i}: money type is not set.")
        if pattern != _PATTERN_WAYBILL and not line.get("commodityCode"):
            err("LINE_COMMODITY", f"Line {i}: commodity code is missing.")
        if _num(line.get("taxPercent")) < 0:
            err("LINE_TAX", f"Line {i}: VAT percent cannot be negative.")

    return errors, warnings


def _settlement_base(payload) -> float:
    """After-discount, ex-VAT total implied by the payload's own lines, in rial.

    Export lines carry no unitPrice — their rial value is stuffIRRValue.
    """
    total = 0.0
    for line in payload.get("invoiceItems") or []:
        if line.get("stuffIRRValue") is not None and line.get("unitPrice") is None:
            gross = _num(line.get("stuffIRRValue"))
        else:
            gross = _num(line.get("unitPrice")) * _num(line.get("amount")) * (
                _num(line.get("equivalentToRial")) or 1)
        total += gross - _num(line.get("discount"))
    return round(total, 2)


def _num(v):
    try:
        return float(v) if v not in (None, "") else 0.0
    except (ValueError, TypeError):
        return 0.0
