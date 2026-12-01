"""Sales Invoice lifecycle hooks (wired in hooks.py doc_events)."""

import frappe

from kariyahesab_integration.kariyahesab_integration.doctype.kariyahesab_settings.kariyahesab_settings import (
    get_settings,
)
from kariyahesab_integration.sync import batch
from kariyahesab_integration.sync.status import SyncStatus


def on_submit(doc, method=None):
    """Optionally auto-queue the invoice for KariyaHesab on submit."""
    settings = get_settings()
    if not settings.enabled or not settings.auto_send_on_submit:
        # Initialize status so the indicator reads "Not Sent" rather than blank.
        if not doc.get("kariya_sync_status"):
            frappe.db.set_value("Sales Invoice", doc.name, "kariya_sync_status",
                                SyncStatus.NOT_SENT, update_modified=False)
        return
    # Enqueue (non-blocking) so a slow API never blocks invoice submission.
    batch.enqueue_invoices([doc.name], triggered_by=f"User:{frappe.session.user}")


def on_cancel(doc, method=None):
    """When a *synced* invoice is cancelled, send a Void to KariyaHesab."""
    settings = get_settings()
    if not settings.enabled:
        return
    if doc.get("kariya_sync_status") != SyncStatus.SENT:
        return  # nothing was registered, nothing to void
    frappe.enqueue(
        "kariyahesab_integration.sync.engine.void_invoice",
        queue="long",
        invoice_name=doc.name,
        triggered_by=f"User:{frappe.session.user}",
    )
