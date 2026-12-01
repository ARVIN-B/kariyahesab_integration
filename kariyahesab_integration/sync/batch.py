"""Batched + parallel synchronization for bulk / scheduled runs.

Concurrency model (safe & idiomatic for Frappe)
------------------------------------------------
True parallelism comes from **multiple background jobs running on multiple RQ worker
processes** — not from threads sharing one DB connection (which is fragile in Frappe).

  * `enqueue_invoices` marks the set `Queued` (one bulk UPDATE), then splits it into
    chunks of `batch_size` and enqueues one job per chunk on the `long` queue.
  * Those jobs run concurrently across the available RQ workers. `max_workers` in
    Settings is the *target* parallelism: we cap the number of chunks dispatched in one
    sweep at `max_workers` so we don't flood the queue (the rest are picked up by the
    next sweep / can be raised by the admin running more workers).
  * `process_batch` runs inside one worker and processes its chunk **sequentially but
    independently** — each invoice is claimed atomically (see engine.claim_invoice), so
    the same invoice is never sent twice even if it appears in two chunks or two sweeps.
  * Per-invoice commits mean one failure never rolls back the rest of the chunk.

This gives real concurrency, is thread-safe and idempotent, and keeps DB access bulk
(one query to find work, one UPDATE to mark queued).
"""

from __future__ import annotations

import frappe

from kariyahesab_integration.kariyahesab_integration.doctype.kariyahesab_settings.kariyahesab_settings import (
    get_settings,
)
from kariyahesab_integration.sync import engine
from kariyahesab_integration.sync.status import SyncStatus

QUEUE = "long"


def find_eligible_invoices(limit: int = None, filters: dict = None) -> list[str]:
    """Bulk-select submitted invoices that still need syncing (single efficient query)."""
    conditions = {
        "docstatus": 1,
        "kariya_sync_status": ["in", SyncStatus.eligible() + [None, ""]],
    }
    if filters:
        conditions.update(filters)
    return frappe.get_all(
        "Sales Invoice",
        filters=conditions,
        pluck="name",
        order_by="posting_date asc, creation asc",
        limit=limit,
    )


def enqueue_invoices(invoice_names: list[str], *, triggered_by: str = None) -> int:
    """Mark invoices Queued and dispatch background batches. Returns count enqueued."""
    if not invoice_names:
        return 0
    settings = get_settings()
    batch_size = max(int(settings.batch_size or 200), 1)
    max_parallel = max(int(settings.max_workers or 5), 1)

    # Bulk-mark Queued (one UPDATE) so the UI reflects state immediately.
    frappe.db.set_value(
        "Sales Invoice", {"name": ["in", invoice_names]},
        "kariya_sync_status", SyncStatus.QUEUED, update_modified=False,
    )
    frappe.db.commit()

    dispatched = 0
    for i, batch in enumerate(_chunks(invoice_names, batch_size)):
        if i >= max_parallel:
            # Leave the rest Queued; the next sweep (or more workers) will pick them up.
            break
        frappe.enqueue(
            "kariyahesab_integration.sync.batch.process_batch",
            queue=QUEUE,
            timeout=3600,
            invoice_names=batch,
            triggered_by=triggered_by,
            job_name=f"kariya-sync-batch[{len(batch)}]",
        )
        dispatched += len(batch)
    return dispatched


def process_batch(invoice_names: list[str], triggered_by: str = None):
    """Worker entry point: process one chunk. Each invoice is isolated."""
    results = []
    for name in invoice_names:
        try:
            results.append((name, engine.sync_invoice(name, triggered_by=triggered_by)))
        except Exception as e:  # noqa: BLE001 — one invoice must not abort the chunk
            frappe.db.rollback()
            frappe.log_error(frappe.get_traceback(), f"KariyaHesab sync failed: {name}")
            engine.set_status(name, SyncStatus.FAILED, error=str(e))
            results.append((name, {"status": SyncStatus.FAILED, "error": str(e)}))
    return results


def _chunks(seq, size):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]
