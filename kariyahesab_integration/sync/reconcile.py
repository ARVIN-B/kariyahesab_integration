"""Reconciliation logic — flag invoices that did not cleanly reach a final Modian state.

Pure, Frappe-free classifier so it can be unit-tested. The report calls `classify()` per
invoice and keeps only the rows it flags.
"""

from __future__ import annotations

from kariyahesab_integration.sync.status import ModianStatus, SyncStatus

# Modian statuses considered a clean, finished outcome (NOT including 18 "needs review").
HEALTHY_FINAL = {14, 17, 19}

SEV_CRITICAL = "Critical"
SEV_WARNING = "Warning"


def classify(sync_status, status_code, hours_since, stuck_hours):
    """Return (reason, severity) for a problem row, or None when the invoice is healthy.

    `hours_since` is hours since the last sync activity (None if unknown).
    `stuck_hours` is the threshold beyond which an in-progress invoice is "stuck".
    """
    code = _as_int(status_code)
    overdue = hours_since is not None and hours_since >= stuck_hours

    if sync_status == SyncStatus.FAILED:
        return ("Failed — needs retry", SEV_CRITICAL)

    if sync_status == SyncStatus.SENT:
        if code == 18:
            return ("Needs taxpayer review (Modian)", SEV_CRITICAL)
        if code in HEALTHY_FINAL:
            return None
        if not overdue:
            return None
        if not code:
            return ("Sent but no Modian status yet", SEV_WARNING)
        # In-progress status (1/3/4/8/9/10/12/15/16) past the threshold.
        return ("Stuck in progress (no final status)", SEV_WARNING)

    if sync_status == SyncStatus.RETRYING:
        return ("Retrying / stalled", SEV_WARNING) if overdue else None

    if sync_status in (SyncStatus.QUEUED, SyncStatus.SENDING):
        return ("Queued/Sending too long", SEV_WARNING) if overdue else None

    if sync_status in (SyncStatus.NOT_SENT, None, ""):
        return ("Submitted but never sent", SEV_WARNING) if overdue else None

    return None


def _as_int(v):
    try:
        return int(v) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None
