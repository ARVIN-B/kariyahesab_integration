"""Whitelisted endpoints called from the UI (form buttons, report actions)."""

import json

import frappe
from frappe import _

from kariyahesab_integration.kariyahesab_integration.doctype.kariyahesab_settings.kariyahesab_settings import (
    get_settings,
)
from kariyahesab_integration.sync import batch, engine, scheduler


def _check_perms():
    if not frappe.has_permission("Sales Invoice", "write"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist()
def send_invoice(invoice_name: str, force: int = 0):
    """Manual 'Send to KariyaHesab' button — synchronous, immediate feedback."""
    _check_perms()
    return engine.sync_invoice(
        invoice_name,
        force=bool(int(force)),
        triggered_by=f"User:{frappe.session.user}",
    )


@frappe.whitelist()
def preview_invoice(invoice_name: str):
    """Dry-run: return the exact payload + accounting-control results without sending."""
    _check_perms()
    return engine.preview_invoice(invoice_name)


@frappe.whitelist()
def inquire_invoice(invoice_name: str):
    """Refresh and return the Modian status for one invoice."""
    _check_perms()
    return engine.inquire_status(invoice_name, triggered_by=f"User:{frappe.session.user}")


@frappe.whitelist()
def send_invoices(invoice_names):
    """Bulk 'Send Selected' from the Unsent/Failed report — enqueued for parallel processing."""
    _check_perms()
    if isinstance(invoice_names, str):
        invoice_names = json.loads(invoice_names)
    enqueued = batch.enqueue_invoices(
        list(invoice_names), triggered_by=f"User:{frappe.session.user}"
    )
    return {"enqueued": enqueued}


@frappe.whitelist()
def run_sync_now():
    """'Run Sync Now' button in Settings — sweep all eligible invoices."""
    _check_perms()
    enqueued = scheduler.run_sweep(triggered_by=f"User:{frappe.session.user}")
    return {"enqueued": enqueued}


@frappe.whitelist()
def seed_code_tables():
    """Re-seed Currency/UOM/Country mappings and the City lookup from the shipped CSVs."""
    if not frappe.has_permission("KariyaHesab Settings", "write"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    from kariyahesab_integration.setup.seed import seed_all
    return seed_all()


@frappe.whitelist()
def register_items(item_codes):
    """Register the given Items as commodities in the Kisan terminal.

    Pre-registration is mandatory — invoices are rejected (status 1,
    'CommodityCode') for unregistered goods, except lading/bourse patterns.
    """
    if not frappe.has_permission("Item", "write"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    if isinstance(item_codes, str):
        item_codes = json.loads(item_codes)
    return engine.register_items(list(item_codes), triggered_by=f"User:{frappe.session.user}")


@frappe.whitelist()
def register_all_items():
    """Bulk-register every sellable Item that has a 13-digit Stuff Id (background)."""
    if not frappe.has_permission("Item", "write"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    names = frappe.get_all(
        "Item",
        filters={"disabled": 0, "kariya_stuff_id": ["is", "set"]},
        pluck="name",
    )
    for i in range(0, len(names), 100):
        frappe.enqueue(
            "kariyahesab_integration.sync.engine.register_items",
            queue="long", item_codes=names[i : i + 100],
            triggered_by=f"User:{frappe.session.user}",
        )
    return {"enqueued": len(names)}


@frappe.whitelist()
def register_payment(invoice_name: str, payment):
    """Register a payment for a credit / cash+credit invoice (InvoicePaymentTerminal)."""
    _check_perms()
    if isinstance(payment, str):
        payment = json.loads(payment)
    return engine.register_payment(invoice_name, payment,
                                   triggered_by=f"User:{frappe.session.user}")


@frappe.whitelist()
def inquire_buyer(customer: str):
    """Validate a Customer's identity fields against the Kisan buyer inquiry service."""
    if not frappe.has_permission("Customer", "read"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    c = frappe.db.get_value(
        "Customer", customer,
        ["kariya_buyer_type", "kariya_meli", "kariya_economic_code", "kariya_postal_code"],
        as_dict=True) or {}
    settings = get_settings()
    settings.ensure_ready()
    client = settings.build_client()
    envelope = client.inquiry_buyer({
        "type": str(c.get("kariya_buyer_type") or "1"),
        "nationalcode": c.get("kariya_meli") or "",
        "postalcode": c.get("kariya_postal_code") or "",
        "economiccode": c.get("kariya_economic_code") or "",
    })
    data = envelope.get("data") or {}
    return {"ok": not envelope.get("error") and bool(data),
            "message": envelope.get("message"),
            "user": (data.get("user") if isinstance(data, dict) else None),
            "is_active": (data.get("isActive") if isinstance(data, dict) else None)}


@frappe.whitelist()
def test_connection():
    """Real connectivity check: log in to /identity/api/ServiceToken and fetch a token.

    Does not register anything — only verifies credentials and reachability.
    """
    if not frappe.has_permission("KariyaHesab Settings", "write"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    settings = get_settings()
    try:
        settings.ensure_ready()
        token = settings.get_token(force_refresh=True)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "summary": _("Login failed: {0}").format(str(e))}
    return {
        "ok": True,
        "summary": _("Connected to {0}. Token acquired (valid ~10 min).").format(settings.base_url),
        "token_preview": (token[:12] + "…") if token else None,
    }
