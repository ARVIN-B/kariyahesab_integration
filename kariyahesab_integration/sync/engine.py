"""Single-invoice synchronization against the Kisan / mizeOnline API.

Flow:
  1. atomically claim the invoice (idempotency / thread-safety),
  2. build the v6 payload,
  3. submit via the client (token + retry/backoff handled there),
  4. interpret the normalized ParsedResponse,
  5. transition the invoice status and write an audit log.

Called directly (manual send) and from parallel workers (batch).
"""

from __future__ import annotations

import frappe
from frappe.utils import now_datetime

from kariyahesab_integration.client.exceptions import PermanentError, TransientError
from kariyahesab_integration.kariyahesab_integration.doctype.kariyahesab_settings.kariyahesab_settings import (
    get_settings,
)
from kariyahesab_integration.kariyahesab_integration.doctype.kariyahesab_sync_log.kariyahesab_sync_log import (
    create_log,
)
from kariyahesab_integration.sync import builder, controls
from kariyahesab_integration.sync.status import FinalStatus, ModianStatus, SyncStatus

SUBJECT_LABELS = {1: "Register", 2: "Correction", 3: "Void", 4: "Return"}


def claim_invoice(invoice_name: str) -> bool:
    """Atomically move an eligible invoice to `Sending`. Returns False if already claimed."""
    frappe.db.sql(
        """
        UPDATE `tabSales Invoice`
        SET kariya_sync_status = %(sending)s
        WHERE name = %(name)s
          AND docstatus = 1
          AND (kariya_sync_status IS NULL OR kariya_sync_status IN %(eligible)s)
        """,
        {
            "sending": SyncStatus.SENDING,
            "name": invoice_name,
            "eligible": tuple(SyncStatus.eligible() + [SyncStatus.QUEUED]),
        },
    )
    frappe.db.commit()
    return frappe.db._cursor.rowcount == 1


def set_status(invoice_name, status, *, error=None, factornum=None, retry_count=None,
               unique_id=None, tracking_id=None, status_code=None):
    values = {"kariya_sync_status": status, "kariya_last_sync_time": now_datetime()}
    if error is not None:
        values["kariya_last_error"] = (error or "")[:500]
    if factornum:
        values["kariya_factornum"] = factornum
    if retry_count is not None:
        values["kariya_retry_count"] = retry_count
    if unique_id:
        values["kariya_unique_id"] = unique_id
    if tracking_id:
        values["kariya_tracking_id"] = tracking_id
    if status_code is not None:
        values["kariya_status_code"] = status_code
    frappe.db.set_value("Sales Invoice", invoice_name, values, update_modified=False)
    frappe.db.commit()


def sync_invoice(invoice_name: str, *, force: bool = False, triggered_by: str = None) -> dict:
    settings = get_settings()
    settings.ensure_ready()

    if not force and not claim_invoice(invoice_name):
        current = frappe.db.get_value("Sales Invoice", invoice_name, "kariya_sync_status")
        if current == SyncStatus.SENT:
            return {"status": SyncStatus.SENT, "skipped": True, "reason": "already sent"}
        return {"status": current, "skipped": True, "reason": "claimed by another worker"}
    if force:
        set_status(invoice_name, SyncStatus.SENDING)

    invoice = frappe.get_doc("Sales Invoice", invoice_name)
    builder.validate_invoice(invoice, settings)

    # Persist the deterministic uniqueId up-front so retries are idempotent.
    unique_id = builder.unique_id_for(invoice)
    if not invoice.get("kariya_unique_id"):
        set_status(invoice_name, SyncStatus.SENDING, unique_id=unique_id)

    subject, payload = builder.build_payload(invoice, settings)

    # Accounting preflight — block the send if controls fail.
    errors, _warnings = controls.run(invoice, payload)
    if errors:
        msg = "; ".join(e["message"] for e in errors)
        set_status(invoice_name, SyncStatus.FAILED, error="Preflight failed: " + msg,
                   retry_count=0)
        create_log(reference_name=invoice_name, operation=SUBJECT_LABELS.get(subject, "Register"),
                   endpoint="(preflight)", request_payload=payload, error_message=msg,
                   started_at=now_datetime(), triggered_by=triggered_by,
                   final_status=FinalStatus.FAILED)
        return {"status": SyncStatus.FAILED, "error": msg, "preflight": errors}

    return _execute(invoice, settings, subject, payload, triggered_by)


def void_invoice(invoice_name: str, *, triggered_by: str = None) -> dict:
    """Cancel a registered invoice in Modian, choosing the right operation:

      * status 14 (posted in Karpoosheh)  -> InvoiceRevok (ابطال)
      * pre-queue statuses (1/2/3/4)      -> DeleteByUniqueId
      * anything else (in transit, 18...) -> refuse with a clear message

    Called from on_cancel; safe to call manually too.
    """
    settings = get_settings()
    if not settings.enabled:
        return {"status": "skipped", "reason": "integration disabled"}
    settings.ensure_ready()
    invoice = frappe.get_doc("Sales Invoice", invoice_name)

    # Always refresh the Modian status first — delete/void eligibility depends on it.
    inquiry = inquire_status(invoice_name, triggered_by=triggered_by)
    status_code = _as_int(inquiry.get("status_code"))

    if status_code in ModianStatus.DELETABLE:
        return _delete_registration(invoice, settings, triggered_by)
    if status_code == ModianStatus.IN_KARPOOSHEH:
        return _revoke_registration(invoice, settings, triggered_by)

    msg = (f"Invoice is in Modian status {status_code} "
           f"({ModianStatus.title(status_code)}) — it can only be deleted before "
           f"reaching the tax queue, or voided once posted in Karpoosheh (14).")
    create_log(reference_name=invoice_name, operation="Void", endpoint="(routing)",
               request_payload={"status_code": status_code}, error_message=msg,
               started_at=now_datetime(), triggered_by=triggered_by,
               final_status=FinalStatus.FAILED)
    return {"status": "failed", "error": msg}


def _revoke_registration(invoice, settings, triggered_by) -> dict:
    payload = builder.build_revoke_payload(invoice)
    client = settings.build_client()
    started_at = now_datetime()
    try:
        result = client.revoke_invoice(payload)
    except (TransientError, PermanentError) as e:
        create_log(reference_name=invoice.name, operation="Void", endpoint=client.EP_REVOKE,
                   request_payload=payload, error_message=str(e),
                   http_status=getattr(e, "http_status", None), started_at=started_at,
                   triggered_by=triggered_by, final_status=FinalStatus.FAILED)
        return {"status": "failed", "error": str(e)}
    parsed = result.parsed
    if parsed.success:
        set_status(invoice.name, SyncStatus.VOIDED)
    create_log(reference_name=invoice.name, operation="Void", endpoint=result.endpoint,
               request_payload=payload, response_payload=parsed.raw_body,
               response_summary=parsed.summary(), http_status=parsed.http_status,
               error_message=None if parsed.success else parsed.error_message,
               started_at=started_at, triggered_by=triggered_by,
               final_status=FinalStatus.SUCCESS if parsed.success else FinalStatus.FAILED)
    return {"status": "ok" if parsed.success else "failed", "summary": parsed.summary()}


def _delete_registration(invoice, settings, triggered_by) -> dict:
    unique_id = invoice.get("kariya_unique_id") or builder.unique_id_for(invoice)
    client = settings.build_client()
    started_at = now_datetime()
    try:
        envelope = client.delete_by_unique_id([unique_id])
    except (TransientError, PermanentError) as e:
        create_log(reference_name=invoice.name, operation="Delete", endpoint=client.EP_DELETE,
                   request_payload=[unique_id], error_message=str(e),
                   http_status=getattr(e, "http_status", None), started_at=started_at,
                   triggered_by=triggered_by, final_status=FinalStatus.FAILED)
        return {"status": "failed", "error": str(e)}

    row = _first_row(envelope.get("data") if isinstance(envelope, dict) else None)
    ok = not envelope.get("error") and row.get("status") == 3
    if ok:
        # The registration is gone server-side; reset so the doc could be re-sent.
        frappe.db.set_value("Sales Invoice", invoice.name, {
            "kariya_sync_status": SyncStatus.NOT_SENT, "kariya_factornum": "",
            "kariya_tracking_id": "", "kariya_status_code": None, "kariya_status_title": "",
        }, update_modified=False)
        frappe.db.commit()
    create_log(reference_name=invoice.name, operation="Delete", endpoint=client.EP_DELETE,
               request_payload=[unique_id], response_payload=envelope,
               response_summary=row.get("description") or "",
               error_message=None if ok else (row.get("description") or envelope.get("message")),
               started_at=started_at, triggered_by=triggered_by,
               final_status=FinalStatus.SUCCESS if ok else FinalStatus.FAILED)
    return {"status": "ok" if ok else "failed", "summary": row.get("description") or ""}


def preview_invoice(invoice_name: str) -> dict:
    """Dry-run: build the exact payload and run accounting controls WITHOUT sending.

    Lets the finance team inspect what would be transmitted and catch issues first.
    """
    settings = get_settings()
    invoice = frappe.get_doc("Sales Invoice", invoice_name)
    subject, payload = builder.build_payload(invoice, settings)
    errors, warnings = controls.run(invoice, payload)
    return {"subject": SUBJECT_LABELS.get(subject, "Register"), "payload": payload,
            "errors": errors, "warnings": warnings, "ok": not errors}


def inquire_status(invoice_name: str, *, triggered_by: str = None) -> dict:
    """Ask Kisan for the current Modian status of a sent invoice and store it."""
    settings = get_settings()
    settings.ensure_ready()
    invoice = frappe.db.get_value(
        "Sales Invoice", invoice_name,
        ["kariya_unique_id", "kariya_factornum"], as_dict=True) or {}
    unique_id = invoice.get("kariya_unique_id") or builder.unique_id_for(
        frappe.get_doc("Sales Invoice", invoice_name))

    client = settings.build_client()
    started_at = now_datetime()
    try:
        if unique_id:
            envelope = client.inquiry_by_unique_id(unique_id)
        elif invoice.get("kariya_factornum"):
            envelope = client.inquiry_by_tax_serial(invoice["kariya_factornum"])
        else:
            return {"status": "skipped", "reason": "no uniqueId/taxSerial to inquire"}
    except Exception as e:  # noqa: BLE001
        create_log(reference_name=invoice_name, operation="Inquiry", endpoint="(inquiry)",
                   request_payload={"uniqueId": unique_id}, error_message=str(e),
                   started_at=started_at, triggered_by=triggered_by, final_status=FinalStatus.FAILED)
        return {"status": "error", "error": str(e)}

    row = _first_row(envelope.get("data") if isinstance(envelope, dict) else None)
    status_code = row.get("status")
    title = row.get("statusTitle") or ModianStatus.title(status_code)
    tax_serial = row.get("taxSerialNumber")

    values = {"kariya_status_code": status_code, "kariya_status_title": title}
    if tax_serial and tax_serial.strip("0"):
        values["kariya_factornum"] = tax_serial
    frappe.db.set_value("Sales Invoice", invoice_name, values, update_modified=False)
    frappe.db.commit()

    create_log(reference_name=invoice_name, operation="Inquiry", endpoint=client.EP_INQUIRY_UNIQUE,
               request_payload={"uniqueId": unique_id}, response_payload=envelope,
               response_summary=f"status={status_code} ({title})", started_at=started_at,
               triggered_by=triggered_by, final_status=FinalStatus.SUCCESS)
    return {"status_code": status_code, "status_title": title, "tax_serial": tax_serial}


def register_items(item_codes: list, *, triggered_by: str = None) -> dict:
    """Register Items as commodities in the Kisan terminal (goods/services catalog).

    Invoices are rejected with status 1 ("CommodityCode") unless every line's
    commodity is pre-registered — this is the API's hard prerequisite for all
    patterns except bill-of-lading (8) and bourse (11).
    """
    settings = get_settings()
    settings.ensure_ready()

    rows, skipped = [], []
    for code in item_codes:
        item = frappe.db.get_value(
            "Item", code,
            ["name", "item_code", "item_name", "kariya_kalacode", "kariya_stuff_id",
             "kariya_unit_type", "kariya_tax_percent"],
            as_dict=True)
        if not item:
            skipped.append({"item": code, "reason": "Item not found"})
            continue
        if not item.get("kariya_stuff_id"):
            skipped.append({"item": code,
                            "reason": "Missing 13-digit Stuff Id (stuffid.tax.gov.ir)"})
            continue
        rows.append(builder.build_commodity_payload(item, settings))

    if not rows:
        return {"registered": [], "failed": [], "skipped": skipped}

    client = settings.build_client()
    started_at = now_datetime()
    try:
        envelope = client.register_commodities(rows)
    except (TransientError, PermanentError) as e:
        create_log(reference_doctype="Item", reference_name=item_codes[0],
                   operation="Commodity", endpoint=client.EP_COMMODITY,
                   request_payload=rows, error_message=str(e),
                   http_status=getattr(e, "http_status", None), started_at=started_at,
                   triggered_by=triggered_by, final_status=FinalStatus.FAILED)
        return {"registered": [], "failed": [{"error": str(e)}], "skipped": skipped}

    if envelope.get("error"):
        registered = []
        failed = [{"commodityCode": r["commodityCode"], "error": envelope.get("message")}
                  for r in rows]
    else:
        # Error rows carry rowIndex (1-based) / commodityCode; status 3 = registered.
        data = envelope.get("data")
        results = data if isinstance(data, list) else []
        failures = {}  # commodityCode -> error text
        for i, r in enumerate(results):
            if not isinstance(r, dict) or r.get("status") == 3:
                continue
            idx = _as_int(r.get("rowIndex"))
            code = r.get("commodityCode") or (
                rows[idx - 1]["commodityCode"] if idx and 0 < idx <= len(rows) else None)
            failures[code] = r.get("description") or r.get("title") or "rejected"
        registered = [r["commodityCode"] for r in rows if r["commodityCode"] not in failures]
        failed = [{"commodityCode": c, "error": e} for c, e in failures.items()]

    create_log(reference_doctype="Item", reference_name=item_codes[0],
               operation="Commodity", endpoint=client.EP_COMMODITY,
               request_payload=rows, response_payload=envelope,
               response_summary=f"{len(registered)} registered, {len(failed)} failed, {len(skipped)} skipped",
               error_message="; ".join(f"{f['commodityCode']}: {f['error']}" for f in failed) or None,
               started_at=started_at, triggered_by=triggered_by,
               final_status=FinalStatus.SUCCESS if not failed else FinalStatus.FAILED)
    return {"registered": registered, "failed": failed, "skipped": skipped}


def register_payment(invoice_name: str, payment: dict, *, triggered_by: str = None) -> dict:
    """Register one payment for a credit / cash+credit invoice (InvoicePaymentTerminal).

    `payment` = {"paymentMethod": int, "paymentAmount": number, "paymentDate": "YYYY-MM-DD",
                 "paymentReferenceNumber": optional, "description": optional}
    Method 8 ("other") is forbidden by the service for credit payments.
    """
    import uuid as _uuid

    settings = get_settings()
    settings.ensure_ready()
    tax_serial = frappe.db.get_value("Sales Invoice", invoice_name, "kariya_factornum")
    if not tax_serial:
        frappe.throw(frappe._("Invoice has no tax serial number — register it first."))
    if int(payment.get("paymentMethod") or 0) == 8:
        frappe.throw(frappe._("Payment method 8 (other) is not allowed for credit payments."))

    row = {
        "uniqueId": str(_uuid.uuid4()),
        "taxSerialNumber": tax_serial,
        "paymentMethod": int(payment.get("paymentMethod")),
        "paymentAmount": payment.get("paymentAmount"),
        "paymentDate": builder._to_iso(payment.get("paymentDate")),
        "paymentReferenceNumber": payment.get("paymentReferenceNumber") or "",
        "description": payment.get("description") or "",
    }
    client = settings.build_client()
    started_at = now_datetime()
    try:
        envelope = client.register_payments([row])
    except (TransientError, PermanentError) as e:
        create_log(reference_name=invoice_name, operation="Payment", endpoint=client.EP_PAYMENT,
                   request_payload=row, error_message=str(e),
                   http_status=getattr(e, "http_status", None), started_at=started_at,
                   triggered_by=triggered_by, final_status=FinalStatus.FAILED)
        return {"status": "failed", "error": str(e)}

    result = _first_row(envelope.get("data") if isinstance(envelope, dict) else None)
    ok = not envelope.get("error") and result.get("status") == 3
    create_log(reference_name=invoice_name, operation="Payment", endpoint=client.EP_PAYMENT,
               request_payload=row, response_payload=envelope,
               response_summary=result.get("description") or "",
               error_message=None if ok else (result.get("description") or envelope.get("message")),
               started_at=started_at, triggered_by=triggered_by,
               final_status=FinalStatus.SUCCESS if ok else FinalStatus.FAILED)
    return {"status": "ok" if ok else "failed",
            "summary": result.get("description") or "",
            "tracking_id": result.get("trakingId") or result.get("trackingId")}


def _as_int(v):
    try:
        return int(v) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None


def _first_row(data):
    if isinstance(data, list):
        return data[0] if data else {}
    if isinstance(data, dict):
        return data
    return {}


def _execute(invoice, settings, subject, payload, triggered_by) -> dict:
    client = settings.build_client()
    operation = SUBJECT_LABELS.get(subject, "Register")
    started_at = now_datetime()
    attempts_seen = {"n": 0}
    # isUpdate = edit an invoice THIS document already registered (it has a tax
    # serial). Corrections/returns are fresh registrations that reference the
    # original via referenceTaxSerialNumber, not edits.
    is_update = bool(invoice.get("kariya_factornum"))

    def on_attempt(attempt, http_status, error, retrying):
        attempts_seen["n"] = attempt
        if retrying:
            set_status(invoice.name, SyncStatus.RETRYING, error=error, retry_count=attempt)

    try:
        result = client.submit_invoice(payload, is_update=is_update, on_attempt=on_attempt)
    except (TransientError, PermanentError) as e:
        set_status(invoice.name, SyncStatus.FAILED, error=str(e), retry_count=attempts_seen["n"])
        create_log(
            reference_name=invoice.name, operation=operation, endpoint=client.EP_SUBMIT,
            request_payload=payload, response_payload=getattr(e, "response_body", None),
            http_status=getattr(e, "http_status", None), error_message=str(e),
            retry_count=attempts_seen["n"], started_at=started_at,
            triggered_by=triggered_by, final_status=FinalStatus.FAILED,
        )
        return {"status": SyncStatus.FAILED, "error": str(e)}

    parsed = result.parsed
    if parsed.success:
        set_status(invoice.name, SyncStatus.SENT, error="",
                   factornum=parsed.invoice_number, retry_count=result.attempts,
                   unique_id=parsed.unique_id, tracking_id=parsed.tracking_id,
                   status_code=parsed.status_code)
        final, status_out = FinalStatus.SUCCESS, SyncStatus.SENT
    else:
        set_status(invoice.name, SyncStatus.FAILED, error=parsed.error_message,
                   retry_count=result.attempts, status_code=parsed.status_code,
                   tracking_id=parsed.tracking_id)
        final, status_out = FinalStatus.FAILED, SyncStatus.FAILED

    create_log(
        reference_name=invoice.name, operation=operation, endpoint=result.endpoint,
        request_payload=payload, response_payload=parsed.raw_body,
        response_summary=parsed.summary(), http_status=parsed.http_status,
        error_message=None if parsed.success else parsed.error_message,
        retry_count=result.attempts, started_at=started_at, triggered_by=triggered_by,
        final_status=final, kariya_factornum=parsed.invoice_number,
    )

    # Best-effort immediate status refresh so the invoice shows its Modian state at once,
    # without waiting for the hourly poll. Skipped for the nightly scheduler sweep (the poll
    # covers those, and we avoid doubling API calls on large batches). Never breaks the send.
    interactive = not (triggered_by or "").startswith("Scheduler")
    if parsed.success and settings.inquire_after_send and interactive:
        try:
            inquire_status(invoice.name, triggered_by=triggered_by)
        except Exception:  # noqa: BLE001
            frappe.log_error(frappe.get_traceback(), f"KariyaHesab post-send inquiry: {invoice.name}")

    return {"status": status_out, "factornum": parsed.invoice_number,
            "summary": parsed.summary()}
