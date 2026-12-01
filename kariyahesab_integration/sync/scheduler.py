"""Scheduled synchronization entry point.

`hooks.py` registers `tick` to run hourly. The tick reads the user-configured cron
(`KariyaHesab Settings.sync_cron`, default '0 0 * * *' = daily midnight) and only runs a
sweep when the schedule is due since the last sweep. This makes the cadence fully
configurable from the UI with a single static hook.

croniter ships with Frappe, so importing it here is safe.
"""

from __future__ import annotations

import frappe
from croniter import croniter
from frappe.utils import get_datetime, now_datetime

from kariyahesab_integration.kariyahesab_integration.doctype.kariyahesab_settings.kariyahesab_settings import (
    get_settings,
)
from kariyahesab_integration.sync import batch


def tick():
    """Hourly hook. Runs a sweep only if the configured cron is due."""
    settings = get_settings()
    if not settings.enabled:
        return

    cron = (settings.sync_cron or "0 0 * * *").strip()
    now = now_datetime()
    last = get_datetime(settings.last_sweep_time) if settings.last_sweep_time else None

    if last is not None:
        # The next scheduled time strictly after the last sweep.
        due = croniter(cron, last).get_next(type(now))
        if due > now:
            return  # not due yet

    run_sweep(triggered_by="Scheduler")
    frappe.db.set_value("KariyaHesab Settings", None, "last_sweep_time", now_datetime())
    frappe.db.commit()


def run_sweep(triggered_by: str = "Scheduler") -> int:
    """Find all eligible invoices and enqueue them for parallel processing."""
    invoice_names = batch.find_eligible_invoices()
    return batch.enqueue_invoices(invoice_names, triggered_by=triggered_by)


def poll_pending(limit: int = 500):
    """Hourly: refresh Modian status for sent invoices that aren't in a final state yet.

    Confirms (to the finance team) that each invoice actually progressed to "Posted in
    Karpoosheh" rather than silently stalling. Runs in a background job.
    """
    from kariyahesab_integration.sync.status import ModianStatus, SyncStatus

    settings = get_settings()
    if not settings.enabled:
        return 0

    final = list(ModianStatus.FINAL)
    names = frappe.get_all(
        "Sales Invoice",
        filters={
            "kariya_sync_status": SyncStatus.SENT,
            "kariya_factornum": ["is", "set"],
        },
        or_filters=[
            ["kariya_status_code", "is", "not set"],
            ["kariya_status_code", "not in", final],
        ],
        pluck="name",
        limit=limit,
    )
    if not names:
        return 0
    frappe.enqueue(
        "kariyahesab_integration.sync.scheduler._poll_batch",
        queue="long", timeout=3600, names=names,
    )
    return len(names)


def _poll_batch(names):
    from kariyahesab_integration.sync import engine
    for name in names:
        try:
            engine.inquire_status(name, triggered_by="Scheduler")
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
            frappe.log_error(frappe.get_traceback(), f"KariyaHesab status poll failed: {name}")
