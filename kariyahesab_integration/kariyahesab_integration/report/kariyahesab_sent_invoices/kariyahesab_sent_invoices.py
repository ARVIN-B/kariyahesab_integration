"""Sent Invoices report — successfully synchronized invoices with their last response."""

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
        {"label": _("KariyaHesab No"), "fieldname": "kariya_factornum", "fieldtype": "Data", "width": 130},
        {"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link",
         "options": "Customer", "width": 180},
        {"label": _("Invoice Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 110},
        {"label": _("Sync Time"), "fieldname": "sync_time", "fieldtype": "Datetime", "width": 160},
        {"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 130},
        {"label": _("Modian Status"), "fieldname": "modian_status", "fieldtype": "Data", "width": 170},
        {"label": _("Last Response"), "fieldname": "response_summary", "fieldtype": "Data", "width": 300},
    ]


def get_data(filters):
    conditions = {"docstatus": 1, "kariya_sync_status": SyncStatus.SENT}
    if filters.get("company"):
        conditions["company"] = filters["company"]
    if filters.get("customer"):
        conditions["customer"] = filters["customer"]
    if filters.get("from_date") and filters.get("to_date"):
        conditions["posting_date"] = ["between", [filters["from_date"], filters["to_date"]]]

    invoices = frappe.get_all(
        "Sales Invoice",
        filters=conditions,
        fields=[
            "name as invoice", "kariya_factornum", "customer", "posting_date",
            "kariya_last_sync_time as sync_time", "kariya_sync_status as status",
            "kariya_status_title as modian_status",
        ],
        order_by="kariya_last_sync_time desc",
    )

    # Attach the latest response summary per invoice (single grouped query, no N+1).
    summaries = _latest_summaries([i["invoice"] for i in invoices])
    for inv in invoices:
        inv["response_summary"] = summaries.get(inv["invoice"], "")
    return invoices


def _latest_summaries(names):
    if not names:
        return {}
    rows = frappe.get_all(
        "KariyaHesab Sync Log",
        filters={"reference_name": ["in", names], "final_status": "Success"},
        fields=["reference_name", "response_summary", "creation"],
        order_by="creation desc",
    )
    out = {}
    for r in rows:
        out.setdefault(r["reference_name"], r["response_summary"])
    return out
