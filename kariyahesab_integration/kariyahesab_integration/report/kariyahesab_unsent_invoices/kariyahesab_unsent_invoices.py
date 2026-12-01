"""Unsent / Failed Invoices report — invoices that still need syncing, with recovery actions."""

import frappe
from frappe import _

from kariyahesab_integration.sync.status import SyncStatus


def execute(filters=None):
    filters = filters or {}
    return get_columns(), get_data(filters)


def get_columns():
    return [
        {"label": _("Invoice"), "fieldname": "invoice", "fieldtype": "Link",
         "options": "Sales Invoice", "width": 160},
        {"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link",
         "options": "Customer", "width": 180},
        {"label": _("Company"), "fieldname": "company", "fieldtype": "Link",
         "options": "Company", "width": 150},
        {"label": _("Invoice Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 110},
        {"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 120},
        {"label": _("Retries"), "fieldname": "retry_count", "fieldtype": "Int", "width": 70},
        {"label": _("Failure Reason"), "fieldname": "last_error", "fieldtype": "Data", "width": 320},
        {"label": _("Action"), "fieldname": "send", "fieldtype": "Data", "width": 90},
    ]


def get_data(filters):
    statuses = SyncStatus.eligible()
    conditions = {
        "docstatus": 1,
        "kariya_sync_status": ["in", statuses + [None, ""]],
    }
    if filters.get("company"):
        conditions["company"] = filters["company"]
    if filters.get("customer"):
        conditions["customer"] = filters["customer"]
    if filters.get("status"):
        conditions["kariya_sync_status"] = filters["status"]
    if filters.get("from_date") and filters.get("to_date"):
        conditions["posting_date"] = ["between", [filters["from_date"], filters["to_date"]]]
    if filters.get("min_retries"):
        conditions["kariya_retry_count"] = [">=", filters["min_retries"]]

    rows = frappe.get_all(
        "Sales Invoice",
        filters=conditions,
        fields=[
            "name as invoice", "customer", "company", "posting_date",
            "kariya_sync_status as status", "kariya_retry_count as retry_count",
            "kariya_last_error as last_error",
        ],
        order_by="posting_date asc, creation asc",
    )

    # Per-row "Send" button (calls api.send_invoice via the report JS handler).
    for r in rows:
        r["status"] = r["status"] or SyncStatus.NOT_SENT
        r["send"] = (
            f"""<button class="btn btn-xs btn-primary kariya-send-row" """
            f"""data-invoice="{frappe.utils.escape_html(r['invoice'])}">{_('Send')}</button>"""
        )
    return rows
