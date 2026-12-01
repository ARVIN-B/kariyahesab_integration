"""Reconciliation report — invoices that did not cleanly reach a final Modian state.

Flags: failed sends, invoices needing taxpayer review (status 18), invoices stuck in
progress beyond a threshold, and submitted invoices that were never sent. Each row carries
a reason + severity so finance can act without opening logs.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime, time_diff_in_hours

from kariyahesab_integration.sync import reconcile
from kariyahesab_integration.sync.status import SyncStatus


def execute(filters=None):
    filters = filters or {}
    return get_columns(), get_data(filters)


def get_columns():
    return [
        {"label": _("Severity"), "fieldname": "severity", "fieldtype": "Data", "width": 90},
        {"label": _("Reason"), "fieldname": "reason", "fieldtype": "Data", "width": 230},
        {"label": _("Invoice"), "fieldname": "invoice", "fieldtype": "Link",
         "options": "Sales Invoice", "width": 160},
        {"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link",
         "options": "Customer", "width": 170},
        {"label": _("Sync Status"), "fieldname": "sync_status", "fieldtype": "Data", "width": 120},
        {"label": _("Modian Status"), "fieldname": "modian_status", "fieldtype": "Data", "width": 170},
        {"label": _("Tax Serial"), "fieldname": "tax_serial", "fieldtype": "Data", "width": 180},
        {"label": _("Last Activity"), "fieldname": "last_activity", "fieldtype": "Datetime", "width": 160},
        {"label": _("Hours"), "fieldname": "hours_since", "fieldtype": "Int", "width": 70},
    ]


def get_data(filters):
    stuck_hours = float(filters.get("stuck_hours") or 24)
    now = now_datetime()

    base = {"docstatus": 1}
    if filters.get("company"):
        base["company"] = filters["company"]
    if filters.get("customer"):
        base["customer"] = filters["customer"]

    invoices = frappe.get_all(
        "Sales Invoice",
        filters=base,
        fields=[
            "name as invoice", "customer", "kariya_sync_status as sync_status",
            "kariya_status_code as status_code", "kariya_status_title as modian_status",
            "kariya_factornum as tax_serial", "kariya_last_sync_time", "modified",
        ],
        # Cheap pre-filter: a clean, finalised invoice never needs reconciling.
        or_filters=[
            ["kariya_sync_status", "!=", SyncStatus.SENT],
            ["kariya_sync_status", "is", "not set"],
            ["kariya_status_code", "not in", list(reconcile.HEALTHY_FINAL)],
            ["kariya_status_code", "is", "not set"],
        ],
        limit=5000,
    )

    rows = []
    for inv in invoices:
        last_activity = inv.get("kariya_last_sync_time") or inv.get("modified")
        hours = None
        if last_activity:
            hours = time_diff_in_hours(now, last_activity)
        verdict = reconcile.classify(inv.get("sync_status"), inv.get("status_code"),
                                     hours, stuck_hours)
        if not verdict:
            continue
        reason, severity = verdict
        rows.append({
            "severity": severity,
            "reason": reason,
            "invoice": inv["invoice"],
            "customer": inv.get("customer"),
            "sync_status": inv.get("sync_status") or SyncStatus.NOT_SENT,
            "modian_status": inv.get("modian_status"),
            "tax_serial": inv.get("tax_serial"),
            "last_activity": last_activity,
            "hours_since": int(hours) if hours is not None else None,
        })

    # Critical first, then oldest.
    rows.sort(key=lambda r: (r["severity"] != reconcile.SEV_CRITICAL,
                             -(r["hours_since"] or 0)))
    return rows
